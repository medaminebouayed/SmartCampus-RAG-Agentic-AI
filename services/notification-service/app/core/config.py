"""Configuration centralisée du microservice de notifications SmartCampus.

Ce module est la **source de vérité** pour tous les réglages du service :
transport SMTP (envoi des e-mails transactionnels), Redis (idempotence /
dé-duplication des événements), jeton interne partagé avec les autres
microservices et URL du core-backend pour la job « relances ».

Choix importants :
* `pydantic-settings` lit les variables d'environnement au démarrage ; le
  fichier `.env` local est facultatif (en production, les variables sont
  injectées par docker-compose / Kubernetes).
* Les secrets (mot de passe SMTP et jeton interne) sont typés `SecretStr`
  afin de ne jamais apparaître dans les logs ou les tracebacks.
* `FROM` est le nom canonique demandé dans le cahier des charges ; les alias
  `SMTP_FROM_EMAIL` / `SMTP_FROM_NAME` du `.env` historique du projet sont
  également acceptés (aucune modification du `.env` racine n'est nécessaire).
"""

from __future__ import annotations

from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import AliasChoices, EmailStr, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Tous les réglages du service, surchargeables par variables d'environnement."""

    # ------------------------------------------------------------------
    # Métadonnées générales du service
    # ------------------------------------------------------------------
    APP_NAME: str = "SmartCampus Notification Service"
    APP_ENV: str = "production"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"
    SERVICE_NAME: str = "notification-service"

    # ------------------------------------------------------------------
    # Transport SMTP.
    # SMTP_TLS correspond à STARTTLS (port 587 en général) ; SMTP_SSL à une
    # connexion TLS implicite (port 465). Les deux ne doivent pas être activés
    # simultanément : la validation ci-dessous lève une erreur dans ce cas.
    # ------------------------------------------------------------------
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: SecretStr = SecretStr("")
    SMTP_TLS: bool = True
    SMTP_SSL: bool = False
    SMTP_TIMEOUT_SECONDS: float = 10.0
    SMTP_MAX_RETRIES: int = 3       # nombre de **nouvelles** tentatives après le 1er essai
    SMTP_RETRY_BASE_SECONDS: float = 0.5
    SMTP_RETRY_MAX_SECONDS: float = 4.0
    # Sonde de readiness : ouvre une vraie connexion SMTP + EHLO (sans login
    # pour éviter de consommer un quota d'authentification à chaque probe).
    SMTP_PROBE_ON_READY: bool = True
    SMTP_PROBE_TIMEOUT_SECONDS: float = 3.0

    # Expéditeur : `FROM` est le libellé du contrat, les alias assurent la
    # compatibilité avec le .env existant du dépôt.
    FROM_EMAIL: EmailStr = Field(
        default="no-reply@smartcampus.tn",
        validation_alias=AliasChoices("FROM", "SMTP_FROM_EMAIL", "FROM_EMAIL"),
    )
    FROM_NAME: str = Field(
        default="SmartCampus Admissions",
        validation_alias=AliasChoices("FROM_NAME", "SMTP_FROM_NAME"),
    )

    # ------------------------------------------------------------------
    # Redis : utilisé uniquement pour l'idempotence / la dé-duplication.
    # La clé est positionnée avec SET NX EX avant l'envoi effectif.
    # ------------------------------------------------------------------
    REDIS_URL: str = "redis://:redis_secure_password_2026@redis:6379/0"
    # Variables discrètes : permettent à Kustomize de changer d'hôte sans
    # réécrire une URL complète (le secret fournit uniquement le mot de passe).
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str = "redis_secure_password_2026"
    REDIS_DB: int = 0

    @property
    def redis_url(self) -> str:
        """URL Redis explicite si fournie, sinon construite depuis les variables."""
        if self.REDIS_URL != "redis://:redis_secure_password_2026@redis:6379/0":
            return self.REDIS_URL
        if self.REDIS_PASSWORD:
            return (
                f"redis://:{quote_plus(self.REDIS_PASSWORD)}"
                f"@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
            )
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    IDEMPOTENCY_TTL_SECONDS: int = 86400  # 24 h : une relance journalière ne renvoie pas 2 fois

    # ------------------------------------------------------------------
    # Sécurité inter-services. Toutes les routes /internal/* exigent
    # X-Internal-Token: ${INTERNAL_SERVICE_TOKEN} (cf. CONTRACTS.md §1).
    # ------------------------------------------------------------------
    INTERNAL_SERVICE_TOKEN: SecretStr = SecretStr("")

    # ------------------------------------------------------------------
    # Job de relance « agentique » : le core-backend expose la liste des
    # candidats inactifs. Une réponse 404 est volontairement considérée
    # comme une liste vide si la route n'existe pas encore.
    # ------------------------------------------------------------------
    CORE_BACKEND_URL: str = "http://core-backend:8000"
    REMINDERS_CANDIDATES_PATH: str = "/api/v1/internal/reminders/candidates"
    HTTP_TIMEOUT_SECONDS: float = 5.0
    REMINDER_MAX_ATTEMPTS: int = 3
    REMINDER_ESCALATION_EMAIL: EmailStr = "responsable@smartcampus.tn"

    # ------------------------------------------------------------------
    # Langues et templates.
    # Le service parle français (fr), tunisien / derja (tn) et arabizi.
    # Il n'existe aucun rôle « Admin » : l'escalade cible le Responsable (R).
    # ------------------------------------------------------------------
    DEFAULT_LANGUAGE: str = "fr"
    SUPPORTED_LANGUAGES: tuple[str, ...] = ("fr", "tn", "arabizi")
    MAX_CONTEXT_VALUE_LENGTH: int = 2000  # borne anti-injection / anti-header flooding

    @field_validator("SMTP_PORT")
    @classmethod
    def _validate_smtp_port(cls, valeur: int) -> int:
        """Refuse un port SMTP hors de la plage TCP légale (1-65535)."""
        if not 1 <= valeur <= 65535:
            raise ValueError("SMTP_PORT doit être compris entre 1 et 65535")
        return valeur

    @field_validator("SMTP_MAX_RETRIES", "IDEMPOTENCY_TTL_SECONDS", "REMINDER_MAX_ATTEMPTS")
    @classmethod
    def _validate_positifs(cls, valeur: int) -> int:
        """Les compteurs et TTL doivent être positifs ou nuls."""
        if valeur < 0:
            raise ValueError("Cette valeur ne peut pas être négative")
        return valeur

    @field_validator("SMTP_TLS", "SMTP_SSL", mode="before")
    @classmethod
    def _parse_bool(cls, valeur: object) -> bool:
        """Accepte 'true', '1', 'yes' etc. depuis l'environnement."""
        if isinstance(valeur, bool):
            return valeur
        if isinstance(valeur, str):
            return valeur.strip().lower() in {"true", "1", "yes", "on"}
        return bool(valeur)

    def model_post_init(self, contexte: object) -> None:
        """Vérifie les invariants croisés après la validation des champs."""
        if self.SMTP_TLS and self.SMTP_SSL:
            raise ValueError("SMTP_TLS (STARTTLS) et SMTP_SSL (TLS implicite) sont exclusifs")
        if self.DEFAULT_LANGUAGE not in self.SUPPORTED_LANGUAGES:
            raise ValueError("DEFAULT_LANGUAGE doit appartenir à SUPPORTED_LANGUAGES")

    # ------------------------------------------------------------------
    # Accesseurs « secrets » : le code métier ne manipule jamais directement
    # un SecretStr, uniquement ces propriétés explicites.
    # ------------------------------------------------------------------
    @property
    def smtp_password(self) -> str:
        """Mot de passe SMTP dévoilé uniquement au transport SMTP."""
        return self.SMTP_PASSWORD.get_secret_value()

    @property
    def internal_token_value(self) -> str:
        """Jeton interne dévoilé uniquement à la vérification d'authenticité."""
        return self.INTERNAL_SERVICE_TOKEN.get_secret_value()

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",          # les variables des autres services sont ignorées
        case_sensitive=False,
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Retourne un singleton de configuration (une seule lecture du .env)."""
    return Settings()


# Instance partagée, importée par le reste du service.
settings = get_settings()
