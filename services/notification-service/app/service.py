"""Cœur métier : envoi SMTP, idempotence Redis et relances agentiques.

Trois couches indépendantes et testables :

1. `AiosmtplibTransport` — envoi asynchrone `aiosmtplib`, reconnexion /
   réutilisation de la connexion (pool « d'un client » protégé par un
   `asyncio.Lock`), timeout, retry avec backoff exponentiel, sonde SMTP.
2. `RedisIdempotencyStore` — verrou `SET NX EX` dans Redis. Un événement
   dupliqué ne déclenche **jamais** un second e-mail. Si Redis est down, on
   échoue volontairement « closed » (503) plutôt que de risquer un doublon.
3. `NotificationService` — choisit le modèle, échappe le contexte, applique la
   clé d'idempotence et journalise chaque envoi avec le `request_id`.

`ReminderRunner` interroge le core-backend (`GET .../internal/reminders/
candidates` avec `X-Internal-Token`) ; une réponse 404 est traitée comme une
liste vide, car cette route peut ne pas encore exister (CONTRACTS.md §6).

Rôles : C = Candidat, E = Enseignant, R = Responsable, V = Visiteur.
Il n'existe aucun rôle « Admin » : l'escalade des relances cible un R.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid
from typing import Any, Protocol

import aiosmtplib
import httpx
from email_validator import EmailNotValidError, validate_email
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.errors import (
    SmartCampusError,
    redis_indisponible,
    smtp_indisponible,
)
from app.core.metrics import EMAILS, IDEMPOTENCY_HITS, REMINDERS
from app.core.security import normalize_request_id
from app.templates import normaliser_langue, normaliser_template, rendre_message

logger = logging.getLogger("smartcampus.notification")

# Erreurs transitoires SMTP sur lesquelles on réessaie avec backoff.
_SMTP_RETRYABLE = (aiosmtplib.SMTPException, OSError, TimeoutError)

# Caractères autorisés dans une clé d'idempotence fournie par un appelant.
_CLE_SURE = re.compile(r"[^A-Za-z0-9._:-]")


async def _attendre(second: float) -> None:
    """Petit wrapper autour de `asyncio.sleep`, remplaçable dans les tests."""
    await asyncio.sleep(second)


def valider_adresse(valeur: str | None) -> str:
    """Valide et normalise une adresse e-mail sans requête DNS réseau.

    Lève une `SmartCampusError` (422) plutôt qu'une erreur brute afin que
    l'enveloppe standard du contrat §7 soit toujours respectée.
    """
    if not valeur or not isinstance(valeur, str):
        raise SmartCampusError(
            "VALIDATION_FAILED", "Adresse e-mail destinataire requise", 422, {"champ": "to"}
        )
    try:
        return validate_email(valeur, check_deliverability=False).normalized
    except (EmailNotValidError, ValueError) as exc:
        raise SmartCampusError(
            "VALIDATION_FAILED",
            "Adresse e-mail invalide",
            422,
            {"champ": "to", "detail": str(exc)},
        ) from exc


@dataclass(frozen=True)
class SendResult:
    """Résultat d'un envoi (ou d'un doublon détecté)."""

    status: str                 # "sent" | "skipped_duplicate"
    to: str
    template: str
    language: str
    idempotency_key: str
    message_id: str | None = None
    previous_status: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Sérialisation compacte pour la réponse HTTP de `/internal/email`."""
        return {
            "status": self.status,
            "to": self.to,
            "template": self.template,
            "language": self.language,
            "idempotency_key": self.idempotency_key,
            "message_id": self.message_id,
            "previous_status": self.previous_status,
        }


class SMTPTransport(Protocol):
    """Interface du transport : permet de remplacer SMTP par un faux en test."""

    async def send(self, *, to: str, subject: str, body: str, request_id: str) -> str:
        """Envoie un message texte et retourne son identifiant RFC 5322."""
        ...

    async def probe(self) -> None:
        """Vérifie réellement la disponibilité du serveur SMTP."""
        ...

    def check_configuration(self) -> None:
        """Valide la configuration SMTP sans ouvrir de connexion réseau."""
        ...

    async def close(self) -> None:
        """Ferme la connexion réutilisée, si elle existe."""
        ...


class AiosmtplibTransport:
    """Transport SMTP asynchrone avec connexion réutilisée et retry/backoff."""

    def __init__(self, config: Settings) -> None:
        self.config = config
        self._client: aiosmtplib.SMTP | None = None
        # Un seul client SMTP est conservé ; le verrou évite que deux envois
        # concurrents utilisent la même session (serveurs SMTP non thread-safe).
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Configuration et cycle de vie de la connexion
    # ------------------------------------------------------------------
    def _verifier_configuration(self) -> None:
        """Valide la configuration SMTP avant tout envoi / toute sonde."""
        manquants: list[str] = []
        if not self.config.SMTP_HOST.strip():
            manquants.append("SMTP_HOST")
        if not self.config.SMTP_USER.strip():
            manquants.append("SMTP_USER")
        if not self.config.smtp_password:
            manquants.append("SMTP_PASSWORD")
        if not str(self.config.FROM_EMAIL).strip():
            manquants.append("FROM")
        if manquants:
            # Les valeurs ne sont jamais journalisées : uniquement les noms.
            raise smtp_indisponible(f"Configuration incomplète : {', '.join(manquants)}")

    def _nouveau_client(self, timeout: float) -> aiosmtplib.SMTP:
        """Crée un client `aiosmtplib` selon les réglages TLS/STARTTLS."""
        return aiosmtplib.SMTP(
            hostname=self.config.SMTP_HOST,
            port=self.config.SMTP_PORT,
            username=self.config.SMTP_USER or None,
            password=self.config.smtp_password or None,
            timeout=timeout,
            use_tls=self.config.SMTP_SSL,
            start_tls=self.config.SMTP_TLS,
        )

    async def _connecter_si_necessaire(self) -> aiosmtplib.SMTP:
        """Réutilise la connexion vivante ou en ouvre une nouvelle."""
        if self._client is not None and self._client.is_connected:
            return self._client
        # L'ancienne connexion, si elle existe, est invalide : on la libère.
        await self._fermer_client()
        self._client = self._nouveau_client(self.config.SMTP_TIMEOUT_SECONDS)
        await self._client.connect()   # login automatique si USER/PASSWORD fournis
        return self._client

    async def _fermer_client(self) -> None:
        """Ferme proprement le client courant (QUIT, puis close en secours)."""
        client, self._client = self._client, None
        if client is None:
            return
        try:
            if client.is_connected:
                await client.quit()
            else:
                client.close()
        except Exception as exc:  # noqa: BLE001 — fermeture best-effort
            logger.warning("Fermeture SMTP imparfaite : %s", exc)
            client.close()

    # ------------------------------------------------------------------
    # Construction du message (texte brut uniquement)
    # ------------------------------------------------------------------
    def _construire_message(
        self, *, to: str, subject: str, body: str, request_id: str
    ) -> EmailMessage:
        """Construit un e-mail `text/plain` : aucun HTML n'est injecté."""
        message = EmailMessage()
        expéditeur = formataddr(
            (self.config.FROM_NAME.replace("\n", " ").replace("\r", " "), str(self.config.FROM_EMAIL))
        )
        message["From"] = expéditeur
        message["To"] = to
        message["Subject"] = subject
        message["Date"] = format_datetime(datetime.now(UTC))
        message["Message-ID"] = make_msgid(domain="smartcampus.tn")
        message["X-Request-Id"] = normalize_request_id(request_id)
        message["X-SmartCampus-Service"] = "notification-service"
        # set_content avec subtype="plain" garantit l'absence de balises HTML.
        message.set_content(body, subtype="plain", charset="utf-8")
        return message

    # ------------------------------------------------------------------
    # Envoi avec retry exponentiel
    # ------------------------------------------------------------------
    async def send(self, *, to: str, subject: str, body: str, request_id: str) -> str:
        """Envoie le message ; réessaie `SMTP_MAX_RETRIES` fois en backoff."""
        self._verifier_configuration()
        message = self._construire_message(to=to, subject=subject, body=body, request_id=request_id)
        message_id = str(message["Message-ID"])
        dernier: BaseException | None = None

        for tentative in range(self.config.SMTP_MAX_RETRIES + 1):
            try:
                async with self._lock:
                    client = await self._connecter_si_necessaire()
                    await client.send_message(message)
                logger.info(
                    "SMTP send OK request_id=%s to=%s tentative=%s message_id=%s",
                    request_id, to, tentative + 1, message_id,
                    extra={"request_id": request_id, "event": "smtp_send"},
                )
                return message_id
            except _SMTP_RETRYABLE as exc:
                dernier = exc
                logger.warning(
                    "SMTP send échec request_id=%s to=%s tentative=%s erreur=%s",
                    request_id, to, tentative + 1, type(exc).__name__,
                    extra={"request_id": request_id, "event": "smtp_send_retry"},
                )
                async with self._lock:
                    await self._fermer_client()  # connexion potentiellement cassée
                if tentative >= self.config.SMTP_MAX_RETRIES:
                    break
                delai = min(
                    self.config.SMTP_RETRY_BASE_SECONDS * (2 ** tentative),
                    self.config.SMTP_RETRY_MAX_SECONDS,
                )
                await _attendre(delai)

        raise smtp_indisponible(f"{type(dernier).__name__}: {dernier}") from dernier

    def check_configuration(self) -> None:
        """Valide la config SMTP (HOTE/PORT/USER/PASSWORD/FROM) sans réseau."""
        self._verifier_configuration()

    async def probe(self) -> None:
        """Sonde de readiness : connexion TCP + EHLO réels (pas de login)."""
        self._verifier_configuration()
        client = self._nouveau_client(self.config.SMTP_PROBE_TIMEOUT_SECONDS)
        try:
            await client.connect()
            await client.ehlo()
        finally:
            try:
                if client.is_connected:
                    await client.quit()
                else:
                    client.close()
            except Exception:  # noqa: BLE001 — sonde best-effort
                client.close()

    async def close(self) -> None:
        """Ferme la connexion réutilisée à l'arrêt de l'application."""
        async with self._lock:
            await self._fermer_client()


class IdempotencyStore(Protocol):
    """Interface du stockage d'idempotence (Redis en production, faux en test)."""

    async def claim(self, key: str) -> bool:
        """Réserve la clé de façon atomique ; False si elle existe déjà."""
        ...

    async def get(self, key: str) -> str | None:
        """Lit le statut mémorisé pour une clé déjà réservée."""
        ...

    async def mark(self, key: str, status: str) -> None:
        """Marque la clé comme définitivement traitée."""
        ...

    async def release(self, key: str) -> None:
        """Libère la clé après un échec afin d'autoriser une nouvelle tentative."""
        ...

    async def ping(self) -> None:
        """Vérifie que le stockage est joignable."""
        ...


class RedisIdempotencyStore:
    """Idempotence dans Redis : `SET key processing EX ttl NX`."""

    def __init__(self, redis_client: Redis, ttl_seconds: int) -> None:
        self._redis = redis_client
        self._ttl = ttl_seconds

    async def claim(self, key: str) -> bool:
        """Réservation atomique : un seul gagnant pour une même clé."""
        try:
            return bool(await self._redis.set(key, "processing", ex=self._ttl, nx=True))
        except RedisError as exc:
            raise redis_indisponible(f"SET NX impossible : {exc}") from exc

    async def get(self, key: str) -> str | None:
        """Retourne le statut stocké ('processing' ou 'sent')."""
        try:
            valeur = await self._redis.get(key)
        except RedisError as exc:
            raise redis_indisponible(f"GET impossible : {exc}") from exc
        return valeur.decode("utf-8") if isinstance(valeur, bytes) else valeur

    async def mark(self, key: str, status: str) -> None:
        """Conserve le statut jusqu'à expiration du TTL."""
        try:
            await self._redis.set(key, status, ex=self._ttl, xx=True)
        except RedisError as exc:
            raise redis_indisponible(f"SET impossible : {exc}") from exc

    async def release(self, key: str) -> None:
        """Supprime la clé : un échec d'envoi doit pouvoir être réessayé."""
        try:
            await self._redis.delete(key)
        except RedisError as exc:
            raise redis_indisponible(f"DEL impossible : {exc}") from exc

    async def ping(self) -> None:
        """Ping Redis pour le healthcheck de readiness."""
        try:
            reponse = await self._redis.ping()
        except RedisError as exc:
            raise redis_indisponible(f"PING impossible : {exc}") from exc
        if not reponse:
            raise redis_indisponible("PING sans réponse")


class NotificationService:
    """Orchestre rendu sécurisé, idempotence et envoi SMTP."""

    def __init__(
        self, config: Settings, transport: SMTPTransport, store: IdempotencyStore
    ) -> None:
        self.config = config
        self.transport = transport
        self.store = store

    def cle_idempotence(
        self,
        *,
        to: str,
        template: str,
        language: str,
        context: Mapping[str, Any],
        fournie: str | None = None,
    ) -> str:
        """Construit une clé stable à partir de l'événement complet.

        Une clé fournie par l'appelant (utilisée par les relances journalières)
        est assainie puis préfixée ; sinon un hash SHA-256 du contexte garantit
        que deux événements identiques partagent la même clé.
        """
        if fournie and fournie.strip():
            suffixe = _CLE_SURE.sub("", fournie.strip())[:160]
            if suffixe:
                return f"notif:email:ext:{suffixe}"
        payload = json.dumps(
            {"to": to, "template": template, "language": language, "context": context},
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]
        return f"notif:email:{digest}"

    def _contexte_par_defaut(
        self, cle: str, contexte: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Fournit des valeurs neutres pour les variables non transmises."""
        base: dict[str, Any] = {
            "support_email": str(self.config.FROM_EMAIL),
            "etablissement": "IIT / ISB",
            "jour": date.today().isoformat(),
            "lien": "https://smartcampus.tn",
            "reference": cle.split(":")[-1][:12].upper(),
            "expire_minutes": "10",
            "role": "Candidat",  # C ; E = Enseignant, R = Responsable, V = Visiteur
            "prenom": "",
            "email": "",
            "formation": "",
            "date_rdv": "",
            "heure_rdv": "",
            "enseignant": "",
            "score": "",
            "motif": "",
        }
        base.update(dict(contexte))
        return base

    async def send_email(
        self,
        *,
        to: str,
        template: str,
        context: Mapping[str, Any] | None = None,
        language: str | None = None,
        request_id: str,
        idempotency_key: str | None = None,
    ) -> SendResult:
        """Envoie un e-mail transactionnel, au plus une fois par clé."""
        canonique = normaliser_template(template)
        langue = normaliser_langue(language)
        destinataire = valider_adresse(to)
        contexte = self._contexte_par_defaut("", context or {})
        cle = self.cle_idempotence(
            to=destinataire,
            template=canonique,
            language=langue,
            context=contexte,
            fournie=idempotency_key,
        )
        # La référence affichée dans le message dérive de la clé finale.
        if context is None or "reference" not in context:
            contexte["reference"] = cle.split(":")[-1][:12].upper()

        modele = rendre_message(canonique, langue, contexte)

        try:
            reserve = await self.store.claim(cle)
        except SmartCampusError:
            logger.error(
                "Idempotence indisponible request_id=%s key=%s : envoi refusé",
                request_id, cle, extra={"request_id": request_id},
            )
            raise

        if not reserve:
            precedent = await self.store.get(cle)
            logger.info(
                "Email ignoré (doublon) request_id=%s key=%s template=%s language=%s statut=%s",
                request_id, cle, canonique, langue, precedent,
                extra={"request_id": request_id, "event": "email_duplicate"},
            )
            IDEMPOTENCY_HITS.inc()
            EMAILS.labels(canonique, langue, "skipped_duplicate").inc()
            return SendResult(
                status="skipped_duplicate",
                to=destinataire,
                template=canonique,
                language=langue,
                idempotency_key=cle,
                previous_status=precedent,
            )

        try:
            message_id = await self.transport.send(
                to=destinataire,
                subject=modele.sujet,
                body=modele.corps,
                request_id=request_id,
            )
        except SmartCampusError as exc:
            # La réservation est libérée : une panne SMTP ne doit pas bloquer
            # définitivement un envoi légitime.
            await self.store.release(cle)
            EMAILS.labels(canonique, langue, "failed").inc()
            logger.error(
                "Email échoué request_id=%s key=%s template=%s erreur=%s",
                request_id, cle, canonique, exc.code,
                extra={"request_id": request_id, "event": "email_failed"},
            )
            raise
        except Exception as exc:  # transport tiers inattendu -> 503 standard
            await self.store.release(cle)
            EMAILS.labels(canonique, langue, "failed").inc()
            logger.exception(
                "Email échoué request_id=%s key=%s erreur=%s",
                request_id, cle, type(exc).__name__,
                extra={"request_id": request_id, "event": "email_failed"},
            )
            raise smtp_indisponible(str(exc)) from exc

        await self.store.mark(cle, "sent")
        EMAILS.labels(canonique, langue, "sent").inc()
        logger.info(
            "Email envoyé event=email_sent request_id=%s to=%s template=%s language=%s key=%s message_id=%s",
            request_id, destinataire, canonique, langue, cle, message_id,
            extra={"request_id": request_id, "event": "email_sent"},
        )
        return SendResult(
            status="sent",
            to=destinataire,
            template=canonique,
            language=langue,
            idempotency_key=cle,
            message_id=message_id,
        )


class ReminderRunner:
    """Job « agentic relance » : récupère les candidats inactifs et les relance.

    Le core-backend reste propriétaire des données : ce service ne fait que
    lire la liste via son API interne puis envoyer les e-mails. Les candidats
    déjà relancés le même jour sont dé-dupliqués par clé Redis. Ceux qui ont
    dépassé `REMINDER_MAX_ATTEMPTS` sont escaladés vers un Responsable (R).
    """

    def __init__(
        self,
        config: Settings,
        service: NotificationService,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.config = config
        self.service = service
        self._http_client = http_client  # injection possible pour les tests

    @property
    def url_candidats(self) -> str:
        """URL absolue de la route interne du core-backend."""
        return (
            self.config.CORE_BACKEND_URL.rstrip("/")
            + self.config.REMINDERS_CANDIDATES_PATH
        )

    async def _get_candidats(self, client: httpx.AsyncClient, request_id: str) -> list[Any]:
        """Effectue la requête et normalise la réponse, même si la route est absente."""
        entetes = {
            "X-Internal-Token": self.config.internal_token_value,
            "X-Request-Id": request_id,
            "Accept": "application/json",
        }
        reponse = await client.get(self.url_candidats, headers=entetes)
        if reponse.status_code == 404:
            # La route peut ne pas encore être implémentée : on ne considère
            # pas cela comme une erreur, la job reste saine (0 relance).
            logger.info(
                "Route relances absente du core-backend (404) request_id=%s : liste vide",
                request_id, extra={"request_id": request_id},
            )
            return []
        if reponse.status_code >= 400:
            logger.warning(
                "Core-backend relances HTTP %s request_id=%s : liste vide",
                reponse.status_code, request_id, extra={"request_id": request_id},
            )
            return []
        try:
            donnees = reponse.json()
        except ValueError:
            logger.warning("Réponse relances non JSON request_id=%s", request_id)
            return []
        if isinstance(donnees, list):
            return donnees
        if isinstance(donnees, dict):
            for cle in ("items", "candidates", "results"):
                if isinstance(donnees.get(cle), list):
                    return donnees[cle]
        logger.warning("Format de réponse relances inattendu request_id=%s", request_id)
        return []

    async def fetch_candidates(self, request_id: str) -> list[Any]:
        """Récupère les candidats ; toute panne réseau est dégradée en liste vide."""
        try:
            if self._http_client is not None:
                return await self._get_candidats(self._http_client, request_id)
            async with httpx.AsyncClient(timeout=self.config.HTTP_TIMEOUT_SECONDS) as client:
                return await self._get_candidats(client, request_id)
        except (httpx.HTTPError, OSError) as exc:
            logger.warning(
                "Core-backend injoignable request_id=%s erreur=%s : 0 relance",
                request_id, type(exc).__name__, extra={"request_id": request_id},
            )
            return []

    def _choisir_template(self, candidat: Mapping[str, Any]) -> str:
        """Déduit l'événement à envoyer du profil remonté par le core-backend."""
        brut = candidat.get("template") or candidat.get("modele")
        if brut:
            try:
                return normaliser_template(str(brut))
            except SmartCampusError:
                logger.warning("Template relance inconnu : %s ; défaut 'relance'", brut)
        statut = str(candidat.get("statut", "")).lower()
        if candidat.get("refuse") is True or statut in {"refuse", "rejete", "refus"}:
            return "refus"
        if candidat.get("rdv_id") or candidat.get("appointment_id") or candidat.get("date_rdv"):
            return "rappel_rdv"
        if candidat.get("recommandation_id") is not None:
            return "recommandation"
        return "relance"

    def _contexte_candidat(self, candidat: Mapping[str, Any]) -> dict[str, Any]:
        """Fusionne le bloc `context` et les champs plats du candidat."""
        brut = candidat.get("context") or candidat.get("contexte") or {}
        contexte = dict(brut) if isinstance(brut, Mapping) else {}
        champs = (
            "prenom", "nom", "formation", "etablissement", "lien", "reference",
            "date_rdv", "heure_rdv", "enseignant", "score", "motif", "email",
        )
        for cle in champs:
            if cle in candidat and cle not in contexte:
                contexte[cle] = candidat[cle]
        return contexte

    async def run(self, request_id: str) -> dict[str, int]:
        """Exécute la job et retourne au minimum `{"sent", "escalated"}`."""
        candidats = await self.fetch_candidates(request_id)
        aujourd_hui = date.today().isoformat()
        sent = 0
        escalated = 0
        duplicates = 0
        erreurs = 0

        for candidat in candidats:
            if not isinstance(candidat, Mapping):
                erreurs += 1
                continue
            destinataire = (
                candidat.get("email")
                or candidat.get("destinataire")
                or candidat.get("email_candidat")
            )
            try:
                to = valider_adresse(str(destinataire) if destinataire else None)
            except SmartCampusError:
                logger.warning(
                    "Relance ignorée : adresse invalide request_id=%s candidat=%s",
                    request_id, candidat.get("id"), extra={"request_id": request_id},
                )
                erreurs += 1
                continue

            identifiant = str(
                candidat.get("id") or candidat.get("candidate_id") or to
            )
            template = self._choisir_template(candidat)
            langue = str(
                candidat.get("language") or candidat.get("langue") or self.config.DEFAULT_LANGUAGE
            )
            contexte = self._contexte_candidat(candidat)
            tentatives = candidat.get("attempts", candidat.get("relance_count", 0))
            try:
                tentatives = int(tentatives or 0)
            except (TypeError, ValueError):
                tentatives = 0

            doit_escalader = (
                candidat.get("escalate") is True
                or tentatives >= self.config.REMINDER_MAX_ATTEMPTS
            )
            if doit_escalader:
                # Escalade vers le Responsable (rôle R, aucun rôle Admin).
                contexte_escalade = dict(contexte)
                contexte_escalade["prenom"] = contexte.get("prenom") or "Responsable"
                contexte_escalade["motif"] = (
                    f"Relance n°{tentatives} sans réponse pour {identifiant}"
                )
                cle_escalade = f"escalade:{identifiant}:{aujourd_hui}"
                try:
                    await self.service.send_email(
                        to=str(self.config.REMINDER_ESCALATION_EMAIL),
                        template="relance",
                        context=contexte_escalade,
                        language=langue,
                        request_id=request_id,
                        idempotency_key=cle_escalade,
                    )
                except SmartCampusError as exc:
                    logger.warning(
                        "Escalade échouée request_id=%s candidat=%s code=%s",
                        request_id, identifiant, exc.code,
                        extra={"request_id": request_id},
                    )
                    erreurs += 1
                    REMINDERS.labels("error").inc()
                    continue
                escalated += 1
                REMINDERS.labels("escalated").inc()
                continue

            cle_relance = f"relance:{identifiant}:{template}:{aujourd_hui}"
            try:
                resultat = await self.service.send_email(
                    to=to,
                    template=template,
                    context=contexte,
                    language=langue,
                    request_id=request_id,
                    idempotency_key=cle_relance,
                )
            except SmartCampusError as exc:
                logger.warning(
                    "Relance échouée request_id=%s candidat=%s code=%s",
                    request_id, identifiant, exc.code,
                    extra={"request_id": request_id},
                )
                erreurs += 1
                REMINDERS.labels("error").inc()
                continue

            if resultat.status == "sent":
                sent += 1
                REMINDERS.labels("sent").inc()
            else:
                duplicates += 1
                REMINDERS.labels("duplicate").inc()

        logger.info(
            "Job relances terminé request_id=%s candidats=%s sent=%s escalated=%s doublons=%s erreurs=%s",
            request_id, len(candidats), sent, escalated, duplicates, erreurs,
            extra={"request_id": request_id, "event": "reminders_run"},
        )
        return {
            "sent": sent,
            "escalated": escalated,
            "candidates": len(candidats),
            "duplicates": duplicates,
            "errors": erreurs,
        }
