# Configuration centralisée du service AI Agent / Orchestrateur LangGraph.
# Ce module lit les variables d'environnement et fournit des valeurs par défaut
# sûres pour l'exécution locale et Docker. Les secrets ne doivent jamais être
# hardcodés : ils sont injectés via l'environnement ou le fichier .env.

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Paramètres runtime du service ai-agent-service."""

    # Métadonnées service
    SERVICE_NAME: str = "ai-agent-service"
    APP_ENV: str = "production"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"

    # API / réseau
    HOST: str = "0.0.0.0"
    PORT: int = 8001

    # Sécurité inter-services (CONTRACTS.md section 0/1)
    INTERNAL_SERVICE_TOKEN: str = Field(default="", description="Token X-Internal-Token")

    # URLs des dépendances internes
    CORE_BACKEND_URL: str = "http://core-backend:8000"
    RAG_SERVICE_URL: str = "http://rag-service:8002"

    # LLM (génération locale optionnelle, jamais source de vérité métier)
    OLLAMA_BASE_URL: str = "http://ollama:11434"
    OLLAMA_MODEL: str = "qwen2.5:7b-instruct"
    OLLAMA_TEMPERATURE: float = 0.2
    OLLAMA_TOP_P: float = 0.9
    OLLAMA_MAX_TOKENS: int = 1024
    OLLAMA_TIMEOUT_SECONDS: float = 45.0
    # Génération LLM active par défaut : le modèle local est utilisé pour répondre.
    # Mettre à false uniquement pour des tests deterministes/offline.
    LLM_ENABLED: bool = True

    @field_validator("LLM_ENABLED", mode="before")
    @classmethod
    def parse_llm_enabled(cls, value):
        """Interprète les booléens et les chaînes 'true/false/1/0' de l'environnement."""
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"true", "1", "yes", "on"}
        return bool(value)

    # RAG client / résilience
    HTTP_TIMEOUT_SECONDS: float = 15.0
    HTTP_CONNECT_TIMEOUT_SECONDS: float = 3.0
    HTTP_RETRIES: int = 2
    CIRCUIT_BREAKER_FAILURE_THRESHOLD: int = 4
    CIRCUIT_BREAKER_RECOVERY_SECONDS: float = 30.0

    # Audio (STT/TTS)
    WHISPER_MODEL_SIZE: str = "small"
    WHISPER_DEVICE: str = "cuda"
    WHISPER_COMPUTE_TYPE: str = "float16"
    MAX_AUDIO_BYTES: int = 10 * 1024 * 1024  # 10 Mo, contrainte produit
    MAX_AUDIO_SECONDS: float = 120.0  # 2 minutes
    ALLOWED_AUDIO_MIME_TYPES: str = "audio/wav,audio/x-wav,audio/mpeg,audio/mp3,audio/webm,audio/ogg,audio/mp4,audio/x-m4a"
    TTS_PROVIDER: str = "gtts"  # gtts|none
    TTS_DEFAULT_LANG: str = "fr"

    # Limites API
    MAX_MESSAGE_LENGTH: int = 5000

    # CORS (frontend local/dev; en prod derrière Nginx)
    CORS_ALLOW_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @field_validator("DEBUG", mode="before")
    @classmethod
    def parse_debug(cls, value):
        """Accepte les booléens et chaînes courantes pour DEBUG."""
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.lower() in {"true", "1", "yes", "on", "debug"}
        return bool(value)

    @property
    def cors_origins(self) -> list[str]:
        """Retourne la liste CORS normalisée."""
        return [o.strip() for o in self.CORS_ALLOW_ORIGINS.split(",") if o.strip()]

    @property
    def allowed_audio_mime_types(self) -> set[str]:
        """Retourne l'ensemble des MIME types audio autorisés."""
        return {m.strip().lower() for m in self.ALLOWED_AUDIO_MIME_TYPES.split(",") if m.strip()}


settings = Settings()
