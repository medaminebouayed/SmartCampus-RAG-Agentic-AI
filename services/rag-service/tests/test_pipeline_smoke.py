"""
Test d'intégration hors ligne du pipeline et des endpoints FastAPI.

Toutes les dépendances externes sont simulées : Qdrant, BM25, reranker,
graphe, SQL et Ollama. Ce test prouve que l'orchestration complète
(route → fusion → CRAG → génération → Self-RAG → réponse contractuelle)
fonctionne sans Infrastructure réelle, et que les erreurs/health/métriques
respectent `docs/CONTRACTS.md` §7 et §8.
"""

from __future__ import annotations

from typing import Any, Sequence

import pytest
from fastapi.testclient import TestClient

from app.core.schemas import IndexRequest
from app.rag.pipeline import PipelineDeps, RAGPipeline
from app.rag.pipeline import set_pipeline as set_global_pipeline
from app.rag.sparse import ScoredDoc
from app.rag.vector_store import RetrievedDoc

QUERY = "Quelle est la durée de la licence en informatique ?"
PARENT = (
    "La licence en informatique de l'IIT dure trois ans et comprend six "
    "semestres. Les candidats doivent être titulaires d'un baccalauréat."
)


def make_doc() -> RetrievedDoc:
    """Chunk enfant avec son bloc parent, tel qu'indexé dans Qdrant."""
    return RetrievedDoc(
        id="sha256_12:c0001",
        text="La licence en informatique dure trois ans à l'IIT.",
        score=0.9,
        document_id="sha256_12",
        title="Licence en informatique",
        url="https://www.iit.tn/formation/licence-informatique",
        page=3,
        parent_content=PARENT,
        chunk_id="sha256_12:c0001",
        etablissement="IIT",
        payload={"section": "Durée"},
    )


class FakeStore:
    """Recherche vectorielle déterministe."""

    def search(self, vector: Sequence[float], top_k: int, **_: Any) -> list[RetrievedDoc]:
        return [make_doc()]


class FakeBM25Index:
    """Index BM25 factice."""

    def search(self, query: str, top_k: int) -> list[ScoredDoc]:
        doc = make_doc()
        return [ScoredDoc(doc.id, doc.text, 0.7, doc.payload)]


class FakeBM25Cache:
    """Cache BM25 factice."""

    def get(self) -> FakeBM25Index:
        return FakeBM25Index()

    def invalidate(self) -> None:
        pass


class FakeReranker:
    """Reranker passe-plat."""

    name = "fake"

    def rerank(
        self, query: str, docs: Sequence[RetrievedDoc], top_k: int | None = None
    ) -> list[RetrievedDoc]:
        return list(docs[:top_k]) if top_k is not None else list(docs)


class FakeGraph:
    """Backend graphe vide (aucune relation à ajouter au contexte)."""

    def find_nodes(self, query: str, limit: int = 5) -> list[Any]:
        return []

    def neighbors(self, node_id: str, **_: Any) -> list[Any]:
        return []

    def health_check(self) -> bool:
        return True


class FakeSQL:
    """Source SQL déterministe vide."""

    async def fetch(self, query: str, top_k: int = 5) -> list[Any]:
        return []


class FakeLLM:
    """Ollama simulé : une réponse sourcée pour tous les prompts."""

    async def generate(
        self, prompt: str, *, system: str | None = None, temperature: float | None = None
    ) -> str:
        return f"La licence en informatique dure trois ans. [Source: Licence en informatique, page 3]"


def build_pipeline() -> RAGPipeline:
    """Assemble un pipeline de test sans aucune dépendance réseau."""
    deps = PipelineDeps(
        store=FakeStore(),
        bm25=FakeBM25Cache(),
        reranker=FakeReranker(),
        graph=FakeGraph(),
        sql=FakeSQL(),
        llm=FakeLLM(),
        embed_query_fn=lambda _: [0.1, 0.2, 0.3],
        embed_texts_fn=lambda texts: [[0.1, 0.2, 0.3] for _ in texts],
    )
    return RAGPipeline(deps)


@pytest.mark.asyncio
async def test_pipeline_returns_contract_response() -> None:
    """Le pipeline retourne answer/sources/route/grounded/reflection/branches."""
    result = await build_pipeline().run(QUERY, top_k=3)
    assert result["route"] == "STRUCTURED_SQL"
    assert "trois ans" in result["answer"]
    assert result["sources"][0]["title"] == "Licence en informatique"
    assert result["sources"][0]["page"] == 3
    assert result["grounded"] is True
    assert result["reflection"]["dropped_claims"] == 0
    assert result["branches"]["vector"]["docs"] == 1
    assert result["branches"]["bm25"]["docs"] == 1
    assert result["branches"]["sql"]["rows"] == 0
    assert result["branches"]["fused_top"] == ["sha256_12:c0001"]
    assert result["latency_ms"] >= 0


@pytest.mark.asyncio
async def test_pipeline_honors_benchmark_ablations() -> None:
    """Les ablations de benchmark sont appliquées et explicitement tracées."""
    result = await build_pipeline().run(
        QUERY, top_k=3, explain=True, ablate="no_reranker,no_self_rag"
    )
    assert result["branches"]["ablation"] == ["no_reranker", "no_self_rag"]
    assert "ablation" in result["branches"]["reranker"]["mode"]
    assert "no_self_rag" in result["reflection"]["critique"]
    assert result["grounded"] is True


@pytest.mark.asyncio
async def test_pipeline_retrieve_only_has_no_answer() -> None:
    """`/rag/retrieve` expose les preuves sans génération."""
    result = await build_pipeline().retrieve_only(QUERY, top_k=3)
    assert "answer" not in result
    assert result["documents"][0]["chunk_id"] == "sha256_12:c0001"
    assert result["route"] == "STRUCTURED_SQL"


@pytest.mark.asyncio
async def test_complex_route_activates_two_hop_and_multi_query() -> None:
    """La route comparative active les variantes et le raisonnement à 2 sauts."""
    result = await build_pipeline().retrieve_only(
        "Différence entre la prépa IIT et la licence ISB ?", top_k=3, explain=True
    )
    assert result["route"] == "COMPLEX_MULTI_HOP"
    assert result["branches"]["two_hop"]["docs"] >= 1
    assert result["branches"]["multi_query"]["variants"]
    assert result["branches"]["graph"]["docs"] == 0
    assert result["documents"][0]["excerpt"]


def test_http_contracts_with_test_client() -> None:
    """Health, erreurs standardisées, métriques et /rag/query via TestClient."""
    from app.main import app

    set_global_pipeline(build_pipeline())
    try:
        with TestClient(app) as client:
            live = client.get("/health/live")
            assert live.status_code == 200
            assert live.json() == {"status": "UP", "service": "rag-service"}
            assert "X-Request-ID" in live.headers

            unauthorized = client.post(
                "/internal/index", json=IndexRequest(document_id="sha256_12").model_dump()
            )
            assert unauthorized.status_code == 401
            body = unauthorized.json()["error"]
            assert body["code"] == "RAG_005"
            assert body["request_id"].startswith("req_")

            # Aucune infrastructure réelle dans ces tests : /health/ready
            # doit échouer franchement (503) et nommer les dépendances DOWN.
            ready = client.get("/health/ready")
            assert ready.status_code == 503
            assert ready.json()["dependencies"]["qdrant"] == "DOWN"

            missing = client.get("/route-inexistante")
            assert missing.status_code == 404
            assert missing.json()["error"]["code"] == "RAG_003"

            metrics = client.get("/metrics")
            assert metrics.status_code == 200
            assert "rag_http_requests_total" in metrics.text

            answer = client.post("/rag/query", json={"query": QUERY, "top_k": 3})
            assert answer.status_code == 200
            payload = answer.json()
            assert payload["route"] == "STRUCTURED_SQL"
            assert payload["sources"][0]["page"] == 3
    finally:
        set_global_pipeline(None)
