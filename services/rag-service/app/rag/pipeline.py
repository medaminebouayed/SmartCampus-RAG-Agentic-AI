"""
Orchestration complète du RAG fusionné (Phase 5).

Enchaînement d'une requête `POST /rag/query` :

1. **routage** adaptatif (`DIRECT_LLM`, `STRUCTURED_SQL`, `GRAPH_RAG`,
   `COMPLEX_MULTI_HOP`, `HYBRID_VECTOR_RAG`) ;
2. **retrieval ensemble** en parallèle : dense Qdrant, sparse BM25,
   multi-requêtes + RRF, voisinage graphe (Neo4j/NetworkX) et faits SQL
   déterministes (les branches non pertinentes pour la route sont ignorées) ;
3. **fusion** RRF (k=60) + hybridation alpha puis **reranking** cross-encoder ;
4. **expansion parent** : restitution du bloc parent (~1000 caractères) ;
5. **CRAG** : évaluation et boucle de raffinement, avec refus explicite si
   aucune preuve officielle n'est trouvée ;
6. **génération** Ollama strictement sourcée ;
7. **Self-RAG** : vérification phrase par phrase, suppression/régénération
   des affirmations non supportées.

`explain=true` ajoute dans `branches` les extraits de chaque architecture :
c'est l'interface de démonstration « assemblage de RAG » et d'évaluation.

Toutes les dépendances sont injectables via `PipelineDeps` : aucun test ne
nécessite Qdrant, Neo4j ou Ollama.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Sequence
from urllib.parse import urlparse

from ..core.config import Settings, get_settings
from ..core.errors import RagError, RagErrorCode
from . import (
    crag,
    embeddings,
    fusion,
    generator,
    graph_rag,
    multi_query,
    rerank,
    router,
    self_rag,
    sparse,
    sql_facts,
    vector_store,
)
from .vector_store import RetrievedDoc

logger = logging.getLogger(__name__)


# Une citation n'est produite que depuis une valeur réellement persistée
# (payload Qdrant, DTO core-backend ou propriétés d'un nœud graphe). Aucune URL
# n'est reconstruite à partir d'un hostname, d'une université ou d'une guess.
# `minio://` est accepté : c'est la référence de stockage réelle écrite par le
# backend lors de l'upload d'un document, pas une invention du RAG.
_CITABLE_URL_SCHEMES = frozenset({"http", "https", "minio"})


def _citable_url(value: Any) -> str | None:
    """Normalise une URL persistée, ou renvoie ``None`` (jamais de fabrication)."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or any(char.isspace() for char in url):
        return None
    parsed = urlparse(url)
    if parsed.scheme.lower() not in _CITABLE_URL_SCHEMES:
        return None
    if not parsed.netloc and not parsed.path:
        return None
    return url


def _graph_source_url(metadata: dict[str, Any]) -> str | None:
    """Lit l'URL réelle d'un fait graphe (à plat ou dans ``properties``)."""
    properties = metadata.get("properties")
    if not isinstance(properties, dict):
        properties = {}
    for candidate in (
        metadata.get("url"),
        metadata.get("source_url"),
        properties.get("url"),
        properties.get("source_url"),
        properties.get("sourceUrl"),
    ):
        url = _citable_url(candidate)
        if url:
            return url
    return None


def _citable_page(value: Any) -> int | None:
    """Page positive issue des métadonnées, sinon ``None``."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        page = int(value)
    except (TypeError, ValueError):
        return None
    return page if page > 0 else None


@dataclass
class PipelineDeps:
    """Dépendances remplaçables (tests) ou résolues paresseusement (production)."""

    store: Any | None = None
    bm25: Any | None = None
    reranker: Any | None = None
    graph: Any | None = None
    sql: Any | None = None
    llm: Any | None = None
    embed_query_fn: Callable[[str], list[float]] | None = None
    embed_texts_fn: Callable[[Sequence[str]], list[list[float]]] | None = None


@dataclass(slots=True)
class Evidence:
    """Preuve unifiée (chunk parent, fait graphe ou fait SQL)."""

    text: str
    score: float
    branch: str
    doc: RetrievedDoc | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def context_text(self) -> str:
        """Texte fourni au générateur et à l'évaluateur CRAG."""
        return self.text

    @property
    def id(self) -> str:
        """Identifiant stable (pour RRF, déduplication et diagnostics)."""
        if self.doc is not None:
            return self.doc.id
        return str(self.metadata.get("id", self.text[:64]))

    @property
    def chunk_id(self) -> str:
        """Alias de `id` attendu par l'évaluateur CRAG."""
        return self.id

    @classmethod
    def from_doc(cls, doc: RetrievedDoc) -> "Evidence":
        """Convertit un chunk parent en preuve citée."""
        text = f"{doc.context_text}\n{doc.citation}"
        return cls(text=text, score=doc.score, branch="vector", doc=doc)


@dataclass(slots=True)
class EnsembleResult:
    """Résultat d'un cycle de retrieval (avant évaluation CRAG)."""

    evidence: list[Evidence] = field(default_factory=list)
    documents: list[RetrievedDoc] = field(default_factory=list)
    branches: dict[str, Any] = field(default_factory=dict)
    variants: list[str] = field(default_factory=list)
    fused_ids: list[str] = field(default_factory=list)


class RAGPipeline:
    """Orchestrateur du moteur RAG avancé."""

    def __init__(
        self, deps: PipelineDeps | None = None, settings: Settings | None = None
    ) -> None:
        self.settings = settings or get_settings()
        # En production (aucune dépendance injectée) le client Ollama est
        # installé : variantes multi-requêtes, CRAG et Self-RAG utilisent le
        # LLM. Les tests injectent leurs propres dépendances et restent hors ligne.
        self.deps = deps if deps is not None else PipelineDeps(llm=generator.get_llm_client())
        self.router = router.QueryRouter()
        self.planner = multi_query.QueryPlanner()
        self.crag = crag.CRAGEvaluator(self.planner)
        self.self_rag = self_rag.SelfRAGVerifier()

    # ------------------------------------------------------------------
    # Accès paresseux aux dépendances
    # ------------------------------------------------------------------
    @property
    def store(self) -> Any:
        """Store Qdrant (ou injecté)."""
        return self.deps.store or vector_store.get_store()

    @property
    def reranker(self) -> Any:
        """Reranker cross-encodeur (ou injecté)."""
        return self.deps.reranker or rerank.get_reranker()

    @property
    def graph(self) -> Any:
        """Backend de graphe (ou injecté)."""
        return self.deps.graph or graph_rag.get_graph_backend()

    @staticmethod
    async def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """
        Appelle une dépendance synchrone dans un thread ou une coroutine
        directement. Les deux styles sont supportés pour les tests.
        """
        if inspect.iscoroutinefunction(fn):
            return await fn(*args, **kwargs)
        result = await asyncio.to_thread(fn, *args, **kwargs)
        if inspect.isawaitable(result):
            return await result
        return result

    def _embed_query(self, query: str) -> list[float]:
        """Encode une requête (fonction injectée ou modèle réel)."""
        fn = self.deps.embed_query_fn or embeddings.embed_query
        return list(fn(query))

    def _embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Encode un lot de textes."""
        fn = self.deps.embed_texts_fn or embeddings.embed_texts
        return [list(vector) for vector in fn(texts)]

    def _bm25(self) -> Any:
        """Retourne le cache BM25 (ou l'objet injecté)."""
        return self.deps.bm25 or sparse.get_bm25(self.store)

    async def _sql_facts(self, query: str, top_k: int) -> list[Any]:
        """Récupère les faits tabulaires (client injecté ou core-backend)."""
        client = self.deps.sql or sql_facts.SqlFactsClient()
        facts = client.fetch(query, top_k)
        if inspect.isawaitable(facts):
            facts = await facts
        return list(facts or [])

    # ------------------------------------------------------------------
    # Branches de retrieval
    # ------------------------------------------------------------------
    async def _dense(
        self, query: str, top_k: int, *, explain: bool = False
    ) -> list[RetrievedDoc]:
        """Recherche vectorielle Qdrant."""
        vector = await self._call(self._embed_query, query)
        docs = await self._call(self.store.search, vector, top_k)
        return list(docs or [])

    @staticmethod
    def _scored_to_doc(scored: Any) -> RetrievedDoc:
        """Convertit un résultat BM25 en `RetrievedDoc` (même schéma)."""
        if isinstance(scored, RetrievedDoc):
            return scored
        payload = dict(getattr(scored, "payload", None) or {})
        return RetrievedDoc(
            id=str(getattr(scored, "id", "")),
            text=str(getattr(scored, "text", "")),
            score=float(getattr(scored, "score", 0.0)),
            document_id=str(payload.get("document_id", "")),
            title=str(payload.get("title", "")),
            url=str(payload.get("url") or payload.get("source_url") or ""),
            page=payload.get("page"),
            parent_content=str(payload.get("parent_content", "")),
            chunk_id=str(getattr(scored, "id", "")),
            etablissement=str(payload.get("etablissement", "")),
            payload=payload,
        )

    async def _sparse(self, query: str, top_k: int) -> list[RetrievedDoc]:
        """Recherche BM25 (index reconstruit depuis Qdrant, avec TTL)."""
        cache = self._bm25()
        index = await self._call(cache.get)
        scored = await self._call(index.search, query, top_k)
        return [self._scored_to_doc(item) for item in (scored or [])]

    async def _multi_query_rankings(
        self, query: str, top_k: int
    ) -> tuple[list[str], list[list[str]], dict[str, RetrievedDoc]]:
        """Variantes LLM + classements denses (RAG-Fusion)."""
        variants = await self.planner.generate_variants(
            query, count=4, llm=self.deps.llm
        )
        results = await asyncio.gather(
            *(self._dense(variant, top_k) for variant in variants),
            return_exceptions=True,
        )
        rankings: list[list[str]] = []
        docs_by_id: dict[str, RetrievedDoc] = {}
        for result in results:
            if isinstance(result, BaseException):
                logger.warning("Variante multi-requête en échec : %s", result)
                continue
            rankings.append([doc.id for doc in result])
            for doc in result:
                docs_by_id[doc.id] = doc
        return variants, rankings, docs_by_id

    async def _graph(self, query: str, top_k: int) -> list[Any]:
        """Voisinage graphe (passerelles, prérequis, débouchés)."""
        retriever = graph_rag.GraphRAGRetriever(self.graph)
        facts = await self._call(retriever.retrieve, query, top_k)
        return list(facts or [])

    async def _two_hop(self, query: str, top_k: int) -> Any:
        """Décomposition + recherche à 2 sauts pour une question complexe."""
        return await self.planner.two_hop(
            query, lambda text: self._dense(text, top_k), top_k=top_k
        )

    @staticmethod
    def _branch_stats(
        docs: Sequence[Any], *, explain: bool, key: str = "excerpts"
    ) -> dict[str, Any]:
        """Résumé d'une branche : nombre de documents et meilleur score."""
        stats: dict[str, Any] = {
            "docs": len(docs),
            "score": round(max((float(getattr(d, "score", 0.0)) for d in docs), default=0.0), 4),
        }
        if explain:
            stats[key] = [
                str(getattr(doc, "text", getattr(doc, "context_text", "")))[:300]
                for doc in docs[:3]
            ]
        return stats

    @staticmethod
    def expand_parents(docs: Sequence[RetrievedDoc], top_k: int) -> list[RetrievedDoc]:
        """Remplace les fragments enfants par leur bloc parent, sans doublons."""
        by_parent: dict[str, RetrievedDoc] = {}
        for doc in docs:
            key = doc.parent_content or doc.text
            current = by_parent.get(key)
            if current is None or doc.score > current.score:
                by_parent[key] = replace(doc, text=key) if key else doc
        ordered = sorted(
            by_parent.values(), key=lambda doc: (-float(doc.score), doc.id)
        )
        return ordered[:top_k]

    async def retrieve_ensemble(
        self,
        query: str,
        top_k: int,
        decision: router.RouteDecision,
        *,
        explain: bool = False,
        ablate: str | None = None,
    ) -> EnsembleResult:
        """Exécute les branches utiles en parallèle puis fusionne les résultats."""
        ablate_set = {part.strip() for part in (ablate or "").split(",") if part.strip()}
        route = decision.route
        want_multi = route in {
            router.Route.HYBRID_VECTOR_RAG,
            router.Route.COMPLEX_MULTI_HOP,
            router.Route.GRAPH_RAG,
        }
        want_graph = route in {router.Route.GRAPH_RAG, router.Route.COMPLEX_MULTI_HOP}
        want_sql = route in {router.Route.STRUCTURED_SQL, router.Route.COMPLEX_MULTI_HOP}

        async def _safe(awaitable: Any, label: str, default: Any) -> Any:
            """Isole une branche défaillante pour ne pas casser les autres."""
            try:
                return await awaitable
            except Exception as exc:
                logger.warning("Branche %s indisponible : %s", label, exc)
                return default

        dense_task = asyncio.create_task(_safe(self._dense(query, top_k), "vector", []))
        sparse_task = asyncio.create_task(
            _safe(self._sparse(query, top_k), "bm25", [])
        )
        multi_task = (
            asyncio.create_task(
                _safe(self._multi_query_rankings(query, top_k), "multi_query", ([], [], {}))
            )
            if want_multi
            else None
        )
        graph_task = (
            asyncio.create_task(_safe(self._graph(query, top_k), "graph", []))
            if want_graph
            else None
        )
        sql_task = (
            asyncio.create_task(
                _safe(self._sql_facts(query, top_k), "sql", [])
            )
            if want_sql
            else None
        )
        two_hop_task = (
            asyncio.create_task(_safe(self._two_hop(query, top_k), "two_hop", None))
            if route == router.Route.COMPLEX_MULTI_HOP
            else None
        )

        dense: list[RetrievedDoc] = await dense_task
        sparse_docs: list[RetrievedDoc] = await sparse_task
        variants, multi_rankings, multi_docs = (
            await multi_task if multi_task is not None else ([], [], {})
        )
        graph_facts: list[Any] = await graph_task if graph_task is not None else []
        sql_facts_list: list[Any] = await sql_task if sql_task is not None else []
        two_hop = await two_hop_task if two_hop_task is not None else None

        # --- Fusion des classements (RRF + hybridation alpha) ---
        docs_by_id: dict[str, RetrievedDoc] = {doc.id: doc for doc in dense}
        for doc in sparse_docs:
            docs_by_id.setdefault(doc.id, doc)
        for doc_id, doc in multi_docs.items():
            docs_by_id.setdefault(doc_id, doc)
        rankings: list[list[str]] = [
            [doc.id for doc in dense],
            [doc.id for doc in sparse_docs],
        ] + multi_rankings
        if two_hop is not None:
            # Les documents du 2e saut participent au RRF comme une branche
            # supplémentaire : les prérequis non mentionnés dans la question
            # peuvent ainsi remonter dans le top candidats.
            for doc in two_hop.documents:
                docs_by_id.setdefault(doc.id, doc)
            rankings.append([doc.id for doc in two_hop.documents])
        dense_scores = {doc.id: doc.score for doc in dense}
        sparse_scores = {doc.id: doc.score for doc in sparse_docs}
        fused = fusion.fuse_retrieval_results(
            rankings, dense_scores, sparse_scores, k=self.settings.rrf_k,
            alpha=self.settings.hybrid_alpha,
        )
        ranked = fusion.rank_documents(
            docs_by_id, fused, limit=self.settings.candidate_pool_size
        )

        # --- Reranking puis expansion parent ---
        pool = ranked[: self.settings.candidate_pool_size]
        if "no_reranker" in ablate_set:
            # Ablation contrôlée : la fusion RRF seule est évaluée sans cross-encodeur.
            reranked = pool[: self.settings.rerank_top_k]
            reranker_mode = "disabled (ablation no_reranker)"
        else:
            reranked = await self._call(
                self.reranker.rerank, query, pool, self.settings.rerank_top_k
            )
            reranker_mode = getattr(self.reranker, "name", "custom")
        final_docs = self.expand_parents(list(reranked or []), top_k)

        # --- Preuves unifiées ---
        evidence: list[Evidence] = [Evidence.from_doc(doc) for doc in final_docs]
        for fact in graph_facts:
            evidence.append(
                Evidence(
                    text=f"{fact.text}. [Source: graphe de connaissances]",
                    score=float(fact.score),
                    branch="graph",
                    metadata=fact.metadata,
                )
            )
        for fact in sql_facts_list:
            evidence.append(
                Evidence(
                    text=f"{fact.text} [Source: donnees officielles core-backend]",
                    score=float(fact.score),
                    branch="sql",
                    metadata={**fact.metadata, "data": fact.data},
                )
            )

        # --- Branches diagnostiques (contrat §4) ---
        branches: dict[str, Any] = {
            "vector": self._branch_stats(dense, explain=explain),
            "bm25": self._branch_stats(sparse_docs, explain=explain),
            "graph": self._branch_stats(graph_facts, explain=explain),
            "sql": {"rows": len(sql_facts_list)},
            "fused_top": [doc.id for doc in ranked[:top_k]],
            "router": decision.to_dict(),
            "reranker": {"mode": reranker_mode,
                         "docs": len(reranked or [])},
        }
        if two_hop is not None:
            branches["two_hop"] = {
                "docs": len(two_hop.documents),
                "queries": two_hop.hop_queries,
            }
        if explain:
            branches["sql"]["excerpts"] = [
                str(getattr(fact, "text", ""))[:300] for fact in sql_facts_list[:3]
            ]
            branches["graph"]["excerpts"] = [
                str(getattr(fact, "text", ""))[:300] for fact in graph_facts[:3]
            ]
            branches["multi_query"] = {
                "variants": variants,
                "rankings": [[doc_id for doc_id in ranking[:5]] for ranking in multi_rankings],
            }

        return EnsembleResult(
            evidence=evidence,
            documents=final_docs,
            branches=branches,
            variants=variants,
            fused_ids=branches["fused_top"],
        )

    # ------------------------------------------------------------------
    # Génération et auto-réflexion
    # ------------------------------------------------------------------
    async def generate_response(
        self,
        query: str,
        evidence: Sequence[Evidence],
        route: router.Route,
        language: str,
        *,
        strict: bool = False,
    ) -> str:
        """Génère une réponse sourcée à partir des preuves retenues."""
        texts = [item.context_text for item in evidence]
        return await generator.generate_answer(
            query, texts, route.value, language=language,
            client=self.deps.llm, strict=strict,
        )

    async def _regenerate(
        self, query: str, dropped: Sequence[str], evidence: Sequence[Evidence],
        route: router.Route, language: str,
    ) -> str:
        """Régénération contrainte après détection d'affirmations non sourcées."""
        texts = [item.context_text for item in evidence]
        texts.extend(f"À NE PAS AFFIRMER (non sourcé) : {claim}" for claim in dropped)
        return await generator.generate_answer(
            query, texts, route.value, language=language,
            client=self.deps.llm, strict=True,
        )

    @staticmethod
    def build_sources(evidence: Sequence[Evidence], limit: int) -> list[dict[str, Any]]:
        """
        Déduplique les sources **réellement citables** et les trie.

        Seuls trois artefacts persistés sont admis :

        * un chunk Qdrant (``RetrievedDoc.to_source()``) dont l'URL est réelle ;
        * un fait SQL dont le DTO core-backend porte une URL officielle
          résolue depuis un ``Document`` persisté ;
        * un fait graphe dont les métadonnées (ou ``properties``) portent une
          URL réelle.

        Une preuve sans URL n'est pas une citation : elle est écartée plutôt
        que de fabriquer une URL à partir du hostname ou du nom de formation.
        """
        sources: dict[tuple[str, str, int | None, str], dict[str, Any]] = {}
        for item in evidence:
            payload: dict[str, Any] | None = None
            if item.doc is not None:
                candidate = item.doc.to_source()
                if _citable_url(candidate.get("url")):
                    payload = candidate
            elif item.branch == "sql":
                metadata = item.metadata
                url = _citable_url(metadata.get("url"))
                if url:
                    payload = {
                        "document_id": str(metadata.get("document_id") or ""),
                        "title": str(metadata.get("nom") or "Formation"),
                        "url": url,
                        "page": None,  # une formation n'a pas de page de document
                        "score": round(float(item.score), 4),
                    }
            elif item.branch == "graph":
                url = _graph_source_url(item.metadata)
                if url:
                    properties = item.metadata.get("properties") or {}
                    if not isinstance(properties, dict):
                        properties = {}
                    payload = {
                        "document_id": str(
                            properties.get("document_id")
                            or item.metadata.get("document_id")
                            or item.metadata.get("id")
                            or ""
                        ),
                        "title": str(
                            properties.get("nom")
                            or properties.get("name")
                            or item.metadata.get("id")
                            or "Source graphe"
                        ),
                        "url": url,
                        "page": _citable_page(properties.get("page")),
                        "score": round(float(item.score), 4),
                    }
            if payload is None:
                continue
            key = (
                payload["document_id"], payload["title"], payload["page"], payload["url"]
            )
            current = sources.get(key)
            if current is None or payload["score"] > current["score"]:
                sources[key] = payload
        ordered = sorted(sources.values(), key=lambda source: -source["score"])
        return ordered[:limit]

    # ------------------------------------------------------------------
    # Points d'entrée publics
    # ------------------------------------------------------------------
    async def run(
        self,
        query: str,
        *,
        language: str = "fr",
        top_k: int = 6,
        explain: bool = False,
        conversation_id: int | None = None,
        ablate: str | None = None,
    ) -> dict[str, Any]:
        """Exécute le pipeline complet et retourne la réponse du contrat §4."""
        started = time.perf_counter()
        ablate_set = {part.strip() for part in (ablate or "").split(",") if part.strip()}
        decision = self.router.classify(query, language)
        route = decision.route
        branches: dict[str, Any] = {"router": decision.to_dict()}
        if ablate_set:
            branches["ablation"] = sorted(ablate_set)

        try:
            if route == router.Route.DIRECT_LLM:
                answer = await generator.generate_direct_answer(query, client=self.deps.llm)
                # `grounded=True` signifie ici UNIQUEMENT « réponse
                # conversationnelle sûre » : cette route ne profère aucune
                # affirmation factuelle sur le catalogue officiel, donc
                # `sources=[]` est attendu et légitime. Les routes factuelles,
                # elles, exigent au moins une citation résolvable (ci-dessous).
                branches["direct"] = {"tokens_estimes": len(answer.split()), "factual": False}
                return {
                    "answer": answer,
                    "sources": [],
                    "route": route.value,
                    "grounded": True,  # non-factuel : pas de preuve à citer
                    "reflection": {
                        "verified_claims": 0, "dropped_claims": 0,
                        "critique": "Conversation directe : aucune preuve requise.",
                        "grounded": True,
                    },
                    "branches": branches,
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                }

            # Retrieval + évaluation corrective (boucle de raffinement).
            last_ensemble: EnsembleResult | None = None

            async def retrieve_for_crag(text: str) -> list[Evidence]:
                nonlocal last_ensemble
                current_decision = router.RouteDecision(
                    route=route,
                    confidence=decision.confidence,
                    signals=list(decision.signals),
                    normalized_query=router.normalize_arabizi(text),
                )
                last_ensemble = await self.retrieve_ensemble(
                    text, top_k, current_decision, explain=explain, ablate=ablate
                )
                return last_ensemble.evidence

            outcome = await self.crag.refine(
                query, retrieve_for_crag, llm=self.deps.llm,
                max_loops=self.settings.crag_max_refine_loops,
            )
            if last_ensemble is not None:
                branches.update(last_ensemble.branches)
            branches["crag"] = {
                "status": outcome.status,
                "attempts": [item.to_dict() for item in outcome.evaluations],
                "queries": outcome.queries,
            }

            # Invariant de citabilité : une réponse factuelle sans source
            # résolvable n'est jamais présentée comme grounded. Les preuves
            # non citables (SQL sans URL persistée, graphe sans URL, chunk sans
            # URL) peuvent nourrir le diagnostic mais pas une affirmation.
            sources = self.build_sources(outcome.documents, top_k)
            branches["citations"] = {
                "citable": len(sources),
                "total": len(outcome.documents),
            }

            if outcome.status == "IRRELEVANT" or not outcome.documents or not sources:
                reason = outcome.evaluations[-1].reason if outcome.evaluations else ""
                if not sources and outcome.documents:
                    reason = f"{reason}; aucune preuve avec URL résolvable" if reason else "aucune preuve avec URL résolvable"
                return {
                    "answer": crag.no_information_answer(reason),
                    "sources": [],
                    "route": route.value,
                    "grounded": False,
                    "reflection": {
                        "verified_claims": 0, "dropped_claims": 0,
                        "critique": f"CRAG: {outcome.status} — {reason}",
                        "grounded": False,
                    },
                    "branches": branches,
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                }

            answer = await self.generate_response(
                outcome.final_query or query, outcome.documents, route, language
            )
            evidence_text = "\n\n".join(item.context_text for item in outcome.documents)
            if self.settings.self_rag_enabled and "no_self_rag" not in ablate_set:
                verification = await self.self_rag.verify(
                    answer,
                    evidence_text,
                    query=query,
                    llm=self.deps.llm,
                    regenerate_fn=lambda q, dropped: self._regenerate(
                        q, dropped, outcome.documents, route, language
                    ),
                )
                answer = verification.final_answer
                reflection = verification.to_reflection()
                if verification.regenerated:
                    branches["self_rag"] = {"regenerated": True, "attempts": 2}
            else:
                reflection = {
                    "verified_claims": len(sources), "dropped_claims": 0,
                    "critique": (
                        "Ablation no_self_rag : vérification désactivée pour cette requête."
                        if "no_self_rag" in ablate_set
                        else "SELF_RAG_ENABLED=false : vérification désactivée."
                    ),
                    "grounded": bool(sources),
                }

            return {
                "answer": answer,
                "sources": sources,
                "route": route.value,
                "grounded": bool(sources) and bool(reflection.get("grounded", False)),
                "reflection": reflection,
                "branches": branches,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
        except RagError:
            raise
        except Exception as exc:  # pragma: no cover - garde-fou global
            logger.exception("Erreur inattendue du pipeline RAG")
            raise RagError(
                f"Pipeline RAG en échec : {exc}",
                code=RagErrorCode.INTERNAL_ERROR,
                status_code=500,
            ) from exc

    async def retrieve_only(
        self, query: str, *, language: str = "fr", top_k: int = 10, explain: bool = False
    ) -> dict[str, Any]:
        """Variante sans génération pour `POST /rag/retrieve`."""
        started = time.perf_counter()
        decision = self.router.classify(query, language)
        ensemble = await self.retrieve_ensemble(query, top_k, decision, explain=explain)
        documents: list[dict[str, Any]] = [
            doc.to_dict(include_excerpt=explain) for doc in ensemble.documents
        ]
        for item in ensemble.evidence:
            if item.doc is None:
                documents.append(
                    item.metadata | {
                        "branch": item.branch,
                        "score": round(float(item.score), 4),
                    }
                )
                if explain:
                    documents[-1]["excerpt"] = item.text[:400]
        return {
            "query": query,
            "route": decision.route.value,
            "documents": documents[:top_k],
            "branches": ensemble.branches,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }


# Singleton du pipeline.
_pipeline: RAGPipeline | None = None


def get_pipeline(deps: PipelineDeps | None = None) -> RAGPipeline:
    """Retourne le pipeline singleton (utile pour le endpoint FastAPI)."""
    global _pipeline
    if _pipeline is None or deps is not None:
        _pipeline = RAGPipeline(deps)
    return _pipeline


def set_pipeline(pipeline: RAGPipeline | Any | None) -> None:
    """Injecte un pipeline (tests) ou réinitialise le singleton."""
    global _pipeline
    _pipeline = pipeline
