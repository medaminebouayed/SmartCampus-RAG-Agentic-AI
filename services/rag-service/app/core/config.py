"""
Configuration centralisée du microservice RAG (pydantic-settings).

Toutes les variables sont lues depuis l'environnement (ou depuis un fichier
`.env` éventuellement monté dans le conteneur). Les valeurs par défaut
reflètent le réseau Docker du projet :

* `qdrant` (base vectorielle) ;
* `neo4j` (graphe de connaissances) — avec repli `embedded` (NetworkX) ;
* `ollama` (LLM Qwen 2.5 et modèles de réévaluation) ;
* `core-backend` (source déterministe des faits tarifaires via SQL côté backend).

Les noms de modèles par défaut sont ceux imposés par l'architecture RAG :
`BAAI/bge-m3` pour les embeddings denses et `BAAI/bge-reranker-v2-m3`
pour le cross-encodeur de reranking.

Sécurité : le jeton `INTERNAL_SERVICE_TOKEN` protège les routes `/internal/*`,
qui sont en outre isolées sur le réseau `backend_internal_net`. Les valeurs de
développement ne sont acceptées qu'en development/test ou avec `TESTING=1` :
en production un secret non fourni fait échouer le démarrage explicitement.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Seuil au-delà duquel le gamma d'hybridation devient suspect (documenté pour
# l'interface `/rag/query?explain=true` et les tests de non-régression).
_HYBRID_ALPHA_MIN = 0.0
_HYBRID_ALPHA_MAX = 1.0

_PRODUCTION_ENVS = frozenset({"prod", "production"})
# Valeurs de démonstration laissées pour le développement / les tests.
_DEV_SECRETS = {
    "internal_service_token": ("INTERNAL_SERVICE_TOKEN", "change-me-internal-token"),
    "neo4j_password": ("NEO4J_PASSWORD", "smartcampus_neo4j_2026"),
}


def _parse_bool(value: object) -> bool:
    """Accepte « true/false », « 1/0 » ou un booléen natif."""
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return bool(value)


class Settings(BaseSettings):
    """Paramètres de exécution du service, typés et validés au démarrage."""

    model_config = SettingsConfigDict(
        # Le fichier .env est facultatif : en production les variables sont
        # injectées par docker-compose / Kubernetes.
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",  # les variables des autres services sont ignorées
        populate_by_name=True,
    )

    # ------------------------------------------------------------------
    # Identité du service et journalisation
    # ------------------------------------------------------------------
    service_name: str = "rag-service"
    app_env: str = "development"  # production | staging | development | test
    # Conforme au drapeau utilisé par core-backend : court-circuite les
    # contraintes de production pour la suite de tests hors ligne.
    testing: bool = False
    debug: bool = False
    log_level: str = "INFO"

    # ------------------------------------------------------------------
    # Qdrant — base vectorielle (Phase 1)
    # ------------------------------------------------------------------
    qdrant_host: str = "qdrant"
    qdrant_port: int = 6333
    qdrant_grpc_port: int = 6334
    qdrant_collection_name: str = "smartcampus_rag"
    qdrant_api_key: str | None = None
    qdrant_timeout: float = 30.0

    # ------------------------------------------------------------------
    # Graphe de connaissances (Phase 4) : Neo4j ou graphe embarqué NetworkX
    # `GRAPH_DB_TYPE` est accepté comme alias pour compatibilité avec
    # l'ancien service ai-agent (voir docker-compose.yml).
    # ------------------------------------------------------------------
    graph_backend: Literal["neo4j", "embedded"] = Field(
        default="neo4j",
        validation_alias=AliasChoices("GRAPH_BACKEND", "GRAPH_DB_TYPE", "graph_backend"),
    )
    neo4j_uri: str = "neo4j://neo4j:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "smartcampus_neo4j_2026"
    graph_traversal_depth: int = 2
    graph_max_facts: int = 8

    # ------------------------------------------------------------------
    # Ollama — génération, réformulations et vérification Self-RAG
    # ------------------------------------------------------------------
    ollama_base_url: str = "http://ollama:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    ollama_temperature: float = 0.2
    ollama_top_p: float = 0.9
    ollama_max_tokens: int = 2048
    ollama_timeout: float = 120.0

    # ------------------------------------------------------------------
    # Modèles d'embeddings et de reranking (sentence-transformers)
    # ------------------------------------------------------------------
    embedding_model_name: str = "BAAI/bge-m3"
    embedding_device: str = "cuda"
    # Dimension utilisée uniquement par le bouchon de développement ; en
    # production la taille réelle est lue sur le modèle chargé (voir
    # `app/rag/embeddings.py::get_embedding_dimension`).
    embedding_fake_dim: int = 1024
    reranker_model_name: str = "BAAI/bge-reranker-v2-m3"
    reranker_device: str = "cuda"
    # Désactiver le cross-encodeur ne supprime pas la recherche hybride : le
    # reranker devient un simple « passe-plat » (mode dégradé documenté).
    reranker_enabled: bool = True
    strict_reranker: bool = False

    # Option de développement contrôlée : EMBEDDING_MODEL_NAME n'est alors
    # jamais téléchargé. INTERDIT en production (voir embeddings.py).
    dev_fake_embeddings: bool = False

    # ------------------------------------------------------------------
    # Interconnexion interne (contrats sections 2, 5 et 7)
    # ------------------------------------------------------------------
    core_backend_url: str = "http://core-backend:8000"
    ai_agent_service_url: str = "http://ai-agent-service:8001"
    internal_service_token: str = "change-me-internal-token"
    internal_token_header: str = "X-Internal-Token"
    sql_timeout: float = 10.0

    # ------------------------------------------------------------------
    # Réglages de recherche et d'orchestration (Phases 2, 3 et 5)
    # ------------------------------------------------------------------
    # k de Reciprocal Rank Fusion : la littérature et RAG_ARCHITECTURE.md
    # imposent k = 60.
    rrf_k: int = 60
    hybrid_alpha: float = 0.65
    candidate_pool_size: int = 50
    rerank_top_k: int = 8
    bm25_cache_ttl_seconds: int = 300
    chunk_min_chars: int = 20
    chunk_max_chars: int = 4000
    crag_relevant_threshold: float = 0.55
    crag_ambiguous_threshold: float = 0.25
    crag_max_refine_loops: int = 2
    self_rag_enabled: bool = True
    self_rag_min_overlap: float = 0.25
    request_timeout_seconds: float = 120.0

    # ------------------------------------------------------------------
    # Validateurs : évitent une configuration silencieusement incohérente
    # ------------------------------------------------------------------
    @field_validator("testing", "debug", mode="before")
    @classmethod
    def _booleens(cls, value: object) -> bool:
        """Accepte « true/false », « 1/0 » ou un booléen natif."""
        return _parse_bool(value)

    @field_validator("hybrid_alpha")
    @classmethod
    def _check_alpha(cls, value: float) -> float:
        """Garantit un poids d'hybridation compris dans [0, 1]."""
        if not _HYBRID_ALPHA_MIN <= value <= _HYBRID_ALPHA_MAX:
            raise ValueError("HYBRID_ALPHA doit être compris entre 0 et 1")
        return value

    @field_validator("crag_ambiguous_threshold")
    @classmethod
    def _check_crag_thresholds(cls, value: float, info: object) -> float:
        """Le seuil « ambigu » doit rester inférieur au seuil « pertinent »."""
        relevant = getattr(info, "data", {}).get("crag_relevant_threshold")
        if relevant is not None and value >= relevant:
            raise ValueError(
                "CRAG_AMBIGUOUS_THRESHOLD doit être < CRAG_RELEVANT_THRESHOLD"
            )
        return value

    @field_validator("internal_service_token")
    @classmethod
    def _warn_default_token(cls, value: str) -> str:
        """Signale un jeton interne laissé à sa valeur de démonstration."""
        if value == "change-me-internal-token":
            # Import local pour garder le module importable même sans uvicorn.
            import logging

            logging.getLogger(__name__).warning(
                "INTERNAL_SERVICE_TOKEN utilise la valeur par défaut : "
                "les routes /internal/* ne doivent pas être exposées publiquement."
            )
        return value

    @model_validator(mode="after")
    def _exige_secrets_en_production(self) -> "Settings":
        """
        Échoue explicitement au démarrage si un secret requis est absent en
        production. Development/test et `TESTING=1` gardent leurs valeurs de
        démonstration (aucun .env n'est modifié par ce code).
        """
        if self.testing or self.app_env.strip().lower() not in _PRODUCTION_ENVS:
            return self

        manquants: list[str] = []
        for field, (env_name, placeholder) in _DEV_SECRETS.items():
            if field == "neo4j_password" and self.graph_backend == "embedded":
                continue  # aucun mot de passe Neo4j requis dans ce mode
            value = getattr(self, field)
            fourni = field in self.model_fields_set or any(
                key in os.environ for key in (env_name, env_name.lower())
            )
            if not fourni or not isinstance(value, str) or not value.strip() or value == placeholder:
                manquants.append(env_name)

        if self.dev_fake_embeddings:
            raise ValueError(
                "DEV_FAKE_EMBEDDINGS ne peut pas être activé en production : "
                "les embeddings réels sont obligatoires."
            )
        if manquants:
            raise ValueError(
                "Configuration de production incomplète : "
                + ", ".join(manquants)
                + " doit(nt) être défini(s) explicitement (valeurs de démonstration interdites)."
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Retourne le singleton de configuration (une seule lecture de l'env)."""
    return Settings()


def reload_settings() -> Settings:
    """Force une nouvelle lecture de la configuration (utile aux tests isolés)."""
    get_settings.cache_clear()
    return get_settings()
