"""
Application FastAPI du microservice `rag-service` (port interne 8002).

Routes exposées :

======================================  ==========================================
Méthode / chemin                          Contrat
======================================  ==========================================
POST `/internal/index`                    §3 indexation de chunks + sous-graphe
DELETE `/internal/index/{document_id}`    §3 suppression d'un document
POST `/rag/query`                         §4 réponse sourcée avec explications
POST `/rag/retrieve`                     recherche seule (sans génération)
GET  `/health/live`                       §8 vivacité (aucune dépendance)
GET  `/health/ready`                      §8 Qdrant + Neo4j/NetworkX réels
GET  `/metrics`                           §8 compteurs Prometheus
======================================  ==========================================

Toutes les erreurs utilisent l'enveloppe standard §7 et toutes les réponses
portent l'en-tête `X-Request-ID` (middleware). Les routes `/internal/*` sont
protégées par `X-Internal-Token` **et** par le réseau `backend_internal_net`.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .core import schemas
from .core.config import get_settings
from .core.errors import RagError, RagErrorCode, error_payload
from .core.middleware import RequestIdMiddleware
from .core.metrics import metrics
from .rag import embeddings, generator, graph_rag, pipeline as pipeline_module
from .rag import sparse, vector_store

logging.basicConfig(
    level=get_settings().log_level,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> Any:
    """Journalise la configuration effective à l'ouverture, ferme à la fin."""
    logger.info(
        "Démarrage rag-service : qdrant=%s:%s, collection=%s, graphe=%s, "
        "embeddings=%s, reranker=%s",
        settings.qdrant_host,
        settings.qdrant_port,
        settings.qdrant_collection_name,
        settings.graph_backend,
        settings.embedding_model_name,
        settings.reranker_model_name,
    )
    # Aucun modèle n'est chargé ici : embeddings et reranker sont paresseux.
    yield
    try:
        vector_store.get_store().close()
    except Exception as exc:  # pragma: no cover - fermeture best-effort
        logger.warning("Fermeture Qdrant : %s", exc)


app = FastAPI(
    title="SmartCampus RAG Service",
    version="1.0.0",
    description="Moteur RAG fusionné — Qdrant, BM25, RRF, CrossEncoder, Neo4j, Ollama.",
    lifespan=lifespan,
)
app.add_middleware(RequestIdMiddleware)


# ----------------------------------------------------------------------
# Gestionnaires d'erreurs standardisés (CONTRACTS.md §7)
# ----------------------------------------------------------------------
@app.exception_handler(RagError)
async def handle_rag_error(request: Request, exc: RagError) -> JSONResponse:
    """Convertit toute erreur métier en enveloppe `error` conforme au contrat."""
    metrics.observe_error(exc.code)
    logger.warning("Erreur applicative %s : %s", exc.code, exc.message)
    return JSONResponse(status_code=exc.status_code, content=exc.to_payload())


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Erreurs Pydantic (corps invalide) → `RAG_002`, statut 422."""
    metrics.observe_error(RagErrorCode.VALIDATION_ERROR.value)
    return JSONResponse(
        status_code=422,
        content=error_payload(
            code=RagErrorCode.VALIDATION_ERROR.value,
            message="Corps de requête invalide",
            details={"errors": jsonable_encoder(exc.errors())},
        ),
    )


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """Erreurs HTTP (404, 405, ...) dans le même format que les autres services."""
    code = (
        RagErrorCode.NOT_FOUND.value
        if exc.status_code == 404
        else RagErrorCode.UNAUTHORIZED.value
        if exc.status_code in (401, 403)
        else RagErrorCode.INTERNAL_ERROR.value
    )
    metrics.observe_error(code)
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(
            code=code, message=str(exc.detail), details={"path": request.url.path}
        ),
    )


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """Dernier filet de sécurité : jamais de traceback dans la réponse HTTP."""
    metrics.observe_error(RagErrorCode.INTERNAL_ERROR.value)
    logger.exception("Erreur non gérée sur %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content=error_payload(
            code=RagErrorCode.INTERNAL_ERROR.value,
            message="Erreur interne du service RAG",
            details={"path": request.url.path},
        ),
    )


# ----------------------------------------------------------------------
# Sécurité des routes internes
# ----------------------------------------------------------------------
async def require_internal_token(request: Request) -> None:
    """Vérifie `X-Internal-Token` avec comparaison à temps constant."""
    provided = request.headers.get(settings.internal_token_header, "")
    if not provided or not secrets.compare_digest(
        provided, settings.internal_service_token
    ):
        metrics.observe_error(RagErrorCode.UNAUTHORIZED.value)
        raise RagError(
            "Jeton interne absent ou invalide",
            code=RagErrorCode.UNAUTHORIZED,
            status_code=401,
        )


# ----------------------------------------------------------------------
# Indexation (contrat §3)
# ----------------------------------------------------------------------
@app.post("/internal/index", response_model=schemas.IndexResponse)
async def index_document(
    payload: schemas.IndexRequest, _: None = Depends(require_internal_token)
) -> schemas.IndexResponse:
    """
    Encode les chunks avec BAAI/bge-m3 et les écrit dans Qdrant.

    Le sous-graphe optionnel est envoyé au backend choisi (Neo4j ou NetworkX).
    Le cache BM25 est invalidé immédiatement après l'écriture pour que la
    recherche sparse reflète le nouveau corpus.
    """
    chunks = schemas.validate_chunks(payload.document_id, payload.chunks)
    contents = [chunk.content for chunk in chunks]
    vectors = await asyncio.to_thread(embeddings.embed_texts, contents)
    store = vector_store.get_store()
    # La collection est dimensionnée depuis le modèle (et non en dur), même
    # si le lot de chunks est vide.
    dimension = (
        len(vectors[0]) if vectors else await asyncio.to_thread(embeddings.get_embedding_dimension)
    )
    await asyncio.to_thread(store.ensure_collection, dimension)
    points = await asyncio.to_thread(
        store.upsert_chunks,
        document_id=payload.document_id,
        source_url=payload.source_url,
        etablissement=payload.etablissement,
        title=payload.title,
        chunks=chunks,
        vectors=vectors,
    )

    graph_nodes = 0
    graph_relations = 0
    if payload.graph is not None:
        try:
            backend = graph_rag.get_graph_backend()
            graph_nodes, graph_relations = await asyncio.to_thread(
                backend.upsert,
                payload.graph.nodes,
                payload.graph.relationships,
                payload.document_id,
            )
        except Exception as exc:  # pragma: no cover - dépend de Neo4j
            # L'indexation vectorielle reste acquise même si le graphe échoue.
            logger.error("Indexation du graphe impossible (chunks conservés) : %s", exc)
            metrics.observe_error(RagErrorCode.GRAPH_ERROR.value)

    sparse.get_bm25(store).invalidate()
    return schemas.IndexResponse(
        indexed_chunks=len(chunks),
        graph_nodes=graph_nodes,
        graph_relations=graph_relations,
        qdrant_points=points,
    )


@app.delete("/internal/index/{document_id}", response_model=schemas.DeleteResponse)
async def delete_document(
    document_id: str, _: None = Depends(require_internal_token)
) -> schemas.DeleteResponse:
    """Supprime tous les points Qdrant et les nœuds graphe du document."""
    store = vector_store.get_store()
    deleted = await asyncio.to_thread(store.delete_document, document_id)
    try:
        await asyncio.to_thread(graph_rag.get_graph_backend().delete_document, document_id)
    except Exception as exc:  # pragma: no cover - dépend de Neo4j
        logger.error("Suppression graphe impossible (chunks supprimés) : %s", exc)
        metrics.observe_error(RagErrorCode.GRAPH_ERROR.value)
    sparse.get_bm25(store).invalidate()
    return schemas.DeleteResponse(deleted_chunks=deleted)


# ----------------------------------------------------------------------
# Interrogation (contrat §4)
# ----------------------------------------------------------------------
@app.post("/rag/query", response_model=schemas.QueryResponse)
async def rag_query(payload: schemas.QueryRequest) -> schemas.QueryResponse:
    """Exécute le pipeline complet : route → retrieval → CRAG → Self-RAG."""
    result = await pipeline_module.get_pipeline().run(
        payload.query,
        language=payload.language,
        top_k=payload.top_k,
        explain=payload.explain,
        conversation_id=payload.conversation_id,
        ablate=payload.ablate,
    )
    return schemas.QueryResponse.model_validate(result)


@app.post("/rag/retrieve", response_model=schemas.RetrieveResponse)
async def rag_retrieve(payload: schemas.RetrieveRequest) -> schemas.RetrieveResponse:
    """Retourne les preuves fusionnées sans appeler le générateur."""
    result = await pipeline_module.get_pipeline().retrieve_only(
        payload.query,
        language=payload.language,
        top_k=payload.top_k,
        explain=payload.explain,
    )
    return schemas.RetrieveResponse.model_validate(result)


# ----------------------------------------------------------------------
# Santé et métriques (contrat §8)
# ----------------------------------------------------------------------
@app.get("/health/live")
async def health_live() -> dict[str, str]:
    """Vivacité locale : ne contacte **aucune** dépendance externe."""
    return {"status": "UP", "service": settings.service_name}


@app.get("/health/ready")
async def health_ready() -> Any:
    """Préparation : vérifie réellement Qdrant et le backend de graphe."""
    dependencies: dict[str, str] = {}
    healthy = True

    try:
        await asyncio.to_thread(vector_store.get_store().health_check)
        dependencies["qdrant"] = "UP"
    except Exception as exc:
        logger.error("Health check Qdrant échoué : %s", exc)
        dependencies["qdrant"] = "DOWN"
        healthy = False

    try:
        await asyncio.to_thread(graph_rag.get_graph_backend().health_check)
        dependencies["graph"] = "UP"
    except Exception as exc:
        logger.error("Health check graphe échoué : %s", exc)
        dependencies["graph"] = "DOWN"
        healthy = False

    if not healthy:
        return JSONResponse(
            status_code=503,
            content={
                "status": "DOWN",
                "service": settings.service_name,
                "dependencies": dependencies,
            },
        )
    return {"status": "UP", "service": settings.service_name, "dependencies": dependencies}


@app.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics() -> PlainTextResponse:
    """Exposition Prometheus : requêtes, erreurs et histogramme de latence."""
    return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4")
