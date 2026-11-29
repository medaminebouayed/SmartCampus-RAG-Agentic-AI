"""Limitation de débit Redis avec repli mémoire pour les tests CI.

Les limites imposées par le DOCX (Table 37) sont appliquées par route :

* ``POST /auth/login`` : 5 tentatives/minute par IP + email ;
* ``POST /auth/otp/request`` : 3 envois/heure par IP + email ;
* messages texte : 30/minute par utilisateur + conversation ;
* messages audio : 10/minute par utilisateur + conversation ;
* routes Responsable (GET) : 100/minute.

En cas de dépassement, l'exception ``RATE_LIMIT_EXCEEDED`` porte les en-têtes
``Retry-After``, ``X-RateLimit-Limit``, ``X-RateLimit-Remaining`` et
``X-RateLimit-Reset`` exigés par la Table 29.
"""

import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from fastapi import Request

from app.core.config import settings
from app.core.exceptions import RateLimitExceededException
from app.core.logging import journaliser
import logging


class LimiteurMemoire:
    """Fenêtre glissante en mémoire, utilisée si Redis est indisponible."""

    def __init__(self) -> None:
        self._fenetres: Dict[str, Deque[float]] = defaultdict(deque)

    def tentative(self, cle: str, limite: int, fenetre: int) -> tuple[int, int, int]:
        """Enregistre une tentative et renvoie (restant, reset, retry_after)."""
        maintenant = time.time()
        file_attente = self._fenetres[cle]
        while file_attente and file_attente[0] <= maintenant - fenetre:
            file_attente.popleft()
        if len(file_attente) >= limite:
            retry = max(1, int(file_attente[0] + fenetre - maintenant) + 1)
            return 0, int(file_attente[0] + fenetre), retry
        file_attente.append(maintenant)
        restant = max(0, limite - len(file_attente))
        return restant, int(maintenant + fenetre), 0


class Limiteur:
    """Limiteur Redis avec bascule automatique sur le repli mémoire."""

    def __init__(self) -> None:
        self._redis = None
        self._memoire = LimiteurMemoire()
        if settings.RATE_LIMIT_ENABLED and not settings.TESTING:
            try:
                import redis.asyncio as aioredis

                self._redis = aioredis.from_url(
                    settings.redis_url, decode_responses=True, socket_connect_timeout=1
                )
            except Exception as exc:  # pragma: no cover - dépend de l'environnement
                journaliser(logging.WARNING, "Redis indisponible pour le limiteur", raison=str(exc))
                self._redis = None

    async def verifier(
        self,
        cle: str,
        limite: int,
        fenetre: int,
        request: Optional[Request] = None,
    ) -> Dict[str, str]:
        """Vérifie/quota une clé et renvoie les en-têtes à propager."""
        if not settings.RATE_LIMIT_ENABLED:
            return {}
        maintenant = time.time()
        reset = int(maintenant + fenetre)
        reste, reset, retry = self._memoire.tentative(cle, limite, fenetre)
        if self._redis is not None:
            try:
                cle_redis = f"ratelimit:{cle}"
                pipe = self._redis.pipeline()
                await pipe.incr(cle_redis)
                await pipe.expire(cle_redis, fenetre)
                resultats = await pipe.execute()
                compte = int(resultats[0])
                reste = max(0, limite - compte)
                retry = 0 if compte <= limite else max(1, fenetre)
            except Exception as exc:  # pragma: no cover - réseau
                journaliser(logging.WARNING, "Redis en échec, repli mémoire", raison=str(exc))
        entetes = {
            "X-RateLimit-Limit": str(limite),
            "X-RateLimit-Remaining": str(reste),
            "X-RateLimit-Reset": str(reset),
        }
        if request is not None:
            request.state.rate_limit_headers = entetes
        if retry:
            raise RateLimitExceededException(
                retry_after=retry,
                message=f"Trop de requêtes. Réessayez dans {retry} secondes.",
                limit=limite,
                reset=reset,
            )
        return entetes


def identifiant_client(request: Request) -> str:
    """Identifiant IP robuste derrière un proxy Nginx (X-Forwarded-For)."""
    transmis = request.headers.get("x-forwarded-for", "")
    if transmis:
        return transmis.split(",")[0].strip()
    return request.client.host if request.client else "inconnu"


# Instance partagée, créée au premier usage (évite une connexion Redis à l'import).
_limiteur: Optional[Limiteur] = None


def obtenir_limiteur() -> Limiteur:
    """Renvoie le singleton du limiteur."""
    global _limiteur
    if _limiteur is None:
        _limiteur = Limiteur()
    return _limiteur
