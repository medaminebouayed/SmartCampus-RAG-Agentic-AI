"""Configuration centralisée du service « core-backend ».

Ce module est la source de vérité de tous les paramètres de déploiement. Les
valeurs peuvent être surchargées par variables d'environnement (ou par un
fichier ``.env``), ce qui permet d'utiliser le même code en développement, en
intégration continue (SQLite + mocks) et en production (PostgreSQL + Redis).

Règles fortes imposées par les contrats :

*exactement* quatre acteurs V/C/E/R — aucun cinquième rôle n'existe ici ;

* les jetons access (15 min), refresh (7 jours, rotatifs) et visiteur
  (30 jours glissants) sont stockés dans des cookies httpOnly/Secure/SameSite=Strict ;
* les mots de passe sont hachés avec bcrypt coût 12 ;
* les appels inter-services utilisent un jeton interne partagé.

Le drapeau ``TESTING`` (activé automatiquement par ``tests/conftest.py``)
désactive les appels réseau externes et assouplit les cookies afin que la
suite de tests ne dépende d'aucune infrastructure (PostgreSQL, Redis, MinIO,
ClamAV, services IA...).
"""

from typing import List, Optional
from urllib.parse import quote_plus

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _parse_bool(valeur: object) -> bool:
    """Convertit souplement une valeur textuelle en booléen pour l'environnement."""
    if isinstance(valeur, bool):
        return valeur
    if isinstance(valeur, str):
        return valeur.strip().lower() in ("true", "1", "yes", "on", "debug")
    return bool(valeur)


class Settings(BaseSettings):
    """Tous les réglages du service, typés et validés par Pydantic."""

    # ------------------------------------------------------------------
    # Identification du service et environnement d'exécution
    # ------------------------------------------------------------------
    APP_ENV: str = "production"
    DEBUG: bool = False
    TESTING: bool = False
    # Amorçage de démonstration : désactivé par défaut en production.
    SEED_DEMO_TEACHER: bool = False
    DEMO_TEACHER_EMAIL: Optional[str] = None
    DEMO_TEACHER_PASSWORD: Optional[str] = None
    DEMO_TEACHER_NOM: Optional[str] = None
    DEMO_TEACHER_PRENOM: Optional[str] = None
    LOG_LEVEL: str = "INFO"
    APP_NAME: str = "SmartCampus AI"
    API_V1_STR: str = "/api/v1"

    @field_validator("DEBUG", "TESTING", mode="before")
    @classmethod
    def _booleens(cls, valeur: object) -> bool:
        """Accepte « true/false », « 1/0 » ou un booléen natif."""
        return _parse_bool(valeur)

    # ------------------------------------------------------------------
    # Sécurité : JWT, cookies, bcrypt, chiffrement AES-256 et jeton interne
    # ------------------------------------------------------------------
    # En production cette clé DOIT être surchargée via SECRET_KEY.
    SECRET_KEY: str = "smartcampus-development-secret-key-a-changer-en-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    VISITOR_SESSION_EXPIRE_DAYS: int = 30
    BCRYPT_ROUNDS: int = 12  # coût exigé par le DOCX (section 6.7)
    COOKIE_SECURE: bool = True
    COOKIE_SAMESITE: str = "strict"
    COOKIE_DOMAIN: str | None = None
    # Clé AES-256 ; une valeur de développement est fournie mais doit être remplacée.
    ENCRYPTION_KEY: str = "smartcampus-development-aes256-key-change-me"
    INTERNAL_SERVICE_TOKEN: str = "smartcampus-internal-token-change-me"

    # ------------------------------------------------------------------
    # Réseau : origines autorisées et hôtes
    # ------------------------------------------------------------------
    ALLOWED_ORIGINS: List[str] = [
        "http://localhost:4200",
        "http://localhost:80",
        "https://smartcampus.iit.tn",
        "https://smartcampus.isb.tn",
    ]
    ALLOWED_HOSTS: List[str] = ["*"]

    # ------------------------------------------------------------------
    # Persistance : PostgreSQL (production) et Redis (cache/limiteurs)
    # ------------------------------------------------------------------
    POSTGRES_SERVER: str = "postgres"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "smartcampus_db"
    POSTGRES_USER: str = "smartcampus_user"
    POSTGRES_PASSWORD: str = "smartcampus_secure_password_2026"
    POSTGRES_SSLMODE: str = "disable"
    DATABASE_URL: str = (
        "postgresql+asyncpg://smartcampus_user:smartcampus_secure_password_2026"
        "@postgres:5432/smartcampus_db"
    )
    DATABASE_URL_SYNC: str = (
        "postgresql://smartcampus_user:smartcampus_secure_password_2026"
        "@postgres:5432/smartcampus_db"
    )
    REDIS_URL: str = "redis://:redis_secure_password_2026@redis:6379/0"
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str = "redis_secure_password_2026"
    REDIS_DB: int = 0
    READINESS_TIMEOUT_SECONDS: float = 2.0

    @property
    def database_url(self) -> str:
        """URL async construite depuis les variables discrètes (Compose/K8s)."""
        utilisateur = quote_plus(self.POSTGRES_USER)
        mot_de_passe = quote_plus(self.POSTGRES_PASSWORD)
        base = quote_plus(self.POSTGRES_DB)
        suffixe = (
            f"?sslmode={quote_plus(self.POSTGRES_SSLMODE)}"
            if self.POSTGRES_SSLMODE and self.POSTGRES_SSLMODE != "disable"
            else ""
        )
        return (
            f"postgresql+asyncpg://{utilisateur}:{mot_de_passe}"
            f"@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{base}{suffixe}"
        )

    @property
    def database_url_sync(self) -> str:
        """URL sync construite depuis les mêmes variables discrètes."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)

    @property
    def redis_url(self) -> str:
        """URL Redis construite depuis REDIS_HOST/PORT/PASSWORD/DB."""
        if self.REDIS_PASSWORD:
            return (
                f"redis://:{quote_plus(self.REDIS_PASSWORD)}"
                f"@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
            )
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    # ------------------------------------------------------------------
    # Stockage objets MinIO (S3 compatible) — jamais de filesystem pour les fichiers
    # ------------------------------------------------------------------
    MINIO_ENABLED: bool = True
    MINIO_ENDPOINT: str = "minio:9000"
    MINIO_ROOT_USER: str = "minio_admin"
    MINIO_ROOT_PASSWORD: str = "minio_secure_password_2026"
    MINIO_BUCKET_DOCUMENTS: str = "smartcampus-documents"
    MINIO_BUCKET_AUDIO: str = "smartcampus-audio"
    MINIO_USE_SSL: bool = False

    # ------------------------------------------------------------------
    # Services partenaires (proxy métier)
    # ------------------------------------------------------------------
    AI_AGENT_SERVICE_URL: str = "http://ai-agent-service:8001"
    RAG_SERVICE_URL: str = "http://rag-service:8002"
    NOTIFICATION_SERVICE_URL: str = "http://notification-service:8003"
    OLLAMA_BASE_URL: str = "http://ollama:11434"
    HTTP_TIMEOUT_SECONDS: float = 30.0  # seuil LLM = 30 s (Table 28)

    # ------------------------------------------------------------------
    # Analyse de sécurité des téléversements
    # ------------------------------------------------------------------
    CLAMAV_ENABLED: bool = True
    CLAMAV_HOST: str = "clamav"
    CLAMAV_PORT: int = 3310
    CLAMAV_REQUIRED: bool = False  # True => indisponibilité = 503
    MAX_DOCUMENT_BYTES: int = 50 * 1024 * 1024
    MAX_AUDIO_BYTES: int = 10 * 1024 * 1024
    MAX_AUDIO_DURATION_SECONDS: int = 120
    MAX_JSON_BYTES: int = 1024 * 1024
    RAG_AUTO_INDEX: bool = True

    # ------------------------------------------------------------------
    # Limitation de débit et politique RBAC
    # ------------------------------------------------------------------
    RATE_LIMIT_ENABLED: bool = True
    EXTERNAL_CALLS_ENABLED: bool = True

    # ------------------------------------------------------------------
    # Jeu de données initial (Responsable R à périmètre IIT + ISB)
    # ------------------------------------------------------------------
    FIRST_RESPONSABLE_EMAIL: str = "responsable@smartcampus.tn"
    FIRST_RESPONSABLE_PASSWORD: str = "ResponsableSecurePass2026!"
    FIRST_RESPONSABLE_NAME: str = "Responsable Plateforme"
    RGPD_RETENTION_DAYS: int = 30

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # variables destinées aux autres services ignorées
    )

    @model_validator(mode="after")
    def _verifier_secrets_production(self):
        """Refuse de démarrer en production avec un secret de développement.

        Les valeurs par défaut ci-dessus existent uniquement pour les tests
        (``TESTING=true``) et le développement local ``APP_ENV != production``.
        En production, toute valeur par défaut, de faible entropie ou encore marquée
        ``change-me`` fait échouer le démarrage au lieu de silencieusement
        exposer une clé connue.
        """
        if self.TESTING or self.APP_ENV.strip().lower() != "production":
            return self
        interdits = {
            "smartcampus-development-secret-key-a-changer-en-production",
            "smartcampus-development-aes256-key-change-me",
            "smartcampus-internal-token-change-me",
            "ResponsableSecurePass2026!",
        }
        secrets = {
            "SECRET_KEY": self.SECRET_KEY,
            "ENCRYPTION_KEY": self.ENCRYPTION_KEY,
            "INTERNAL_SERVICE_TOKEN": self.INTERNAL_SERVICE_TOKEN,
            "FIRST_RESPONSABLE_PASSWORD": self.FIRST_RESPONSABLE_PASSWORD,
        }
        problems = []
        for nom, valeur in secrets.items():
            if not valeur or valeur in interdits or "change-me" in valeur.lower():
                problems.append(nom)
            elif nom != "FIRST_RESPONSABLE_PASSWORD" and len(valeur) < 32:
                problems.append(f"{nom} (< 32 caractères)")
        if problems:
            raise ValueError(
                "Secrets de production absents ou faibles : " + ", ".join(problems)
            )
        return self

    # ------------------------------------------------------------------
    # Propriétés pratiques : en tests, cookies non sécurisés et pas de réseau
    # ------------------------------------------------------------------
    @property
    def cookie_secure(self) -> bool:
        """Indique si l'attribut Secure doit être posé sur les cookies."""
        return self.COOKIE_SECURE and not self.TESTING

    @property
    def external_calls_enabled(self) -> bool:
        """Les appels inter-services sont coupés pendant les tests CI."""
        return self.EXTERNAL_CALLS_ENABLED and not self.TESTING

    @property
    def storage_enabled(self) -> bool:
        """MinIO n'est pas contacté pendant les tests CI."""
        return self.MINIO_ENABLED and not self.TESTING

    @property
    def clamav_enabled(self) -> bool:
        """ClamAV n'est pas contacté pendant les tests CI."""
        return self.CLAMAV_ENABLED and not self.TESTING


# Instance unique partagée par tout le service.
settings = Settings()
