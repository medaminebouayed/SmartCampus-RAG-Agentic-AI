"""Orchestrateur one-shot du pipeline SmartCampus.

Chaîne exécutée :

1. ``crawl``   — spider asynchrone (5 sites, robots, sitemaps, MIME réel) ;
2. ``extract`` — PDF / DOCX / DOC / TXT / RTF / ODT / HTML → texte + tableaux ;
3. ``clean``   — NFKC, boilerplate, espaces ;
4. ``chunk``   — chunks hiérarchiques parent (~1000) / enfant (~250) ;
5. ``structure`` — Ollama strict + validation Pydantic + fallback regex ;
6. ``publish`` — core-backend (§2) et rag-service (§3), ou JSONL locaux en dry-run.

Variables d'environnement principales : ``SKIP_CRAWL``, ``OUTPUT_DIR``,
``DRY_RUN``, ``SCRAPE_DIR``, ``PROCESSED_DIR``, ``MAX_DEPTH``, ``MAX_DOCUMENTS``,
``STRUCTURE_BACKEND``, ``OLLAMA_BASE_URL``, ``INTERNAL_SERVICE_TOKEN``.

Le runner ne jamais masque une erreur : chaque document est traité isolément,
les échecs sont comptés et journalisés, et un résumé JSON est écrit dans
``OUTPUT_DIR/pipeline_summary.json``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from crawler.spider import SmartCampusSpider, utc_now
from extractors import extract_file
from preprocessor.chunker import HierarchicalChunker
from preprocessor.text_cleaner import TextCleaner
from publisher import PublishError, StructuredPublisher, log_event
from structurer.models import ChunkContract, IndexPayload, StructuredPayload
from structurer.structurer import Structurer

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger("smartcampus.pipeline")


@dataclass
class PipelineSummary:
    """Compteurs d'exécution, sérialisables dans le résumé JSON."""

    documents_seen: int = 0
    documents_processed: int = 0
    documents_failed: int = 0
    documents_skipped_short: int = 0
    chunks: int = 0
    entities: int = 0
    entities_dropped: int = 0
    entities_low_confidence: int = 0
    published_documents: int = 0
    publish_failures: int = 0
    crawl_errors: int = 0
    errors: List[str] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        """Retourne un dictionnaire propre (pas d'objets dataclass imbriqués)."""
        return asdict(self)


def _env_bool(name: str, default: bool = False) -> bool:
    """Interprète un booléen d'environnement (true/1/yes/on)."""
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    """Interprète un entier d'environnement avec valeur par défaut sûre."""
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        logger.warning("%s n'est pas un entier ; valeur par défaut %d utilisée", name, default)
        return default


class DataPipelineRunner:
    """Exécute toutes les étapes du pipeline et produit les charges utiles."""

    def __init__(
        self,
        raw_data_dir: Optional[str] = None,
        processed_output_dir: Optional[str] = None,
        skip_crawl: Optional[bool] = None,
        dry_run: Optional[bool] = None,
        max_depth: Optional[int] = None,
        max_documents: Optional[int] = None,
        max_concurrency: Optional[int] = None,
        structure_backend: Optional[str] = None,
        publisher: Optional[StructuredPublisher] = None,
    ) -> None:
        self.output_dir = Path(
            processed_output_dir
            or os.environ.get("OUTPUT_DIR")
            or os.environ.get("PROCESSED_DIR")
            or "./data/processed"
        ).resolve()
        self.raw_data_dir = Path(
            raw_data_dir or os.environ.get("SCRAPE_DIR") or "./data/scraped"
        ).resolve()
        self.skip_crawl = (
            _env_bool("SKIP_CRAWL") if skip_crawl is None else skip_crawl
        )
        self.dry_run = _env_bool("DRY_RUN") if dry_run is None else dry_run
        self.max_depth = max_depth if max_depth is not None else _env_int("MAX_DEPTH", 6)
        self.max_documents = max_documents if max_documents is not None else (
            _env_int("MAX_DOCUMENTS", 0) or None
        )
        self.max_concurrency = max_concurrency or _env_int("MAX_CONCURRENCY", 5)

        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.raw_data_dir.mkdir(parents=True, exist_ok=True)

        self.spider = SmartCampusSpider(
            output_dir=str(self.raw_data_dir),
            max_depth=self.max_depth,
            max_concurrency=self.max_concurrency,
            max_documents=self.max_documents,
        )
        self.chunker = HierarchicalChunker()
        self.structurer = Structurer(backend=structure_backend)
        self.publisher = publisher
        self.summary = PipelineSummary()

    # ------------------------------------------------------------------
    # Étape 1 — crawl
    # ------------------------------------------------------------------
    async def run_crawler(self) -> None:
        """Lance le spider, sauf si ``SKIP_CRAWL`` est actif."""
        if self.skip_crawl:
            logger.info("SKIP_CRAWL=true — réutilisation du manifeste / des fichiers présents")
            return
        logger.info("Étape 1/6 — crawl récursif des cinq établissements")
        try:
            await self.spider.run()
        except Exception as exc:  # un crawl partiel reste exploitable
            logger.exception("Le crawl a échoué: %s", exc)
            self.summary.errors.append(f"crawl: {exc}")
        self.summary.crawl_errors = len(self.spider.errors)

    # ------------------------------------------------------------------
    # Étape 2 — lecture du manifeste de provenance
    # ------------------------------------------------------------------
    def _records_from_manifest(self) -> List[Dict[str, Any]]:
        """Lit le manifeste JSONL produit par le spider."""
        records: List[Dict[str, Any]] = []
        manifest = self.raw_data_dir / "manifest.jsonl"
        if not manifest.exists():
            return records
        with open(manifest, "r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    logger.warning("Manifeste ligne %d invalide: %s", line_number, exc)
                    self.summary.errors.append(f"manifest:{line_number}: {exc}")
                    continue
                if record.get("file_path") and Path(record["file_path"]).exists():
                    records.append(record)
                else:
                    logger.warning("Fichier manquant pour %s", record.get("url"))
        return records

    def _records_from_directory(self) -> List[Dict[str, Any]]:
        """Fallback : construit des métadonnées minimales en scannant le dossier."""
        import mimetypes

        records: List[Dict[str, Any]] = []
        for path in sorted(self.raw_data_dir.iterdir()):
            if not path.is_file() or path.suffix.lower() == ".jsonl":
                continue
            # Sans manifeste, on recalcule le SHA-256 réel : la provenance ne
            # doit jamais être une supposition basée sur le nom de fichier.
            sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
            document_id = sha256[:12]
            institution = "IIT"
            lowered = path.name.lower()
            for key, value in (("isb", "ISB"), ("2i2s", "2I2S"), ("nau", "NAU"), ("isa", "ISA")):
                if key in lowered:
                    institution = value
                    break
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            records.append({
                "url": path.as_uri(),
                "title": path.stem,
                "institution": institution,
                "sha256": sha256,
                "mime": mime,
                "bytes": path.stat().st_size,
                "file_path": str(path),
                "document_id": document_id,
            })
        return records

    def _load_records(self) -> List[Dict[str, Any]]:
        """Retourne les documents à traiter (manifest ou scan)."""
        records = self._records_from_manifest()
        if not records:
            records = self._records_from_directory()
        logger.info("Documents à traiter: %d", len(records))
        return records

    # ------------------------------------------------------------------
    # Étapes 2-5 — extraction, nettoyage, chunks, structuration
    # ------------------------------------------------------------------
    def _process_record(self, record: Dict[str, Any]) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
        """Traite un document et retourne ``(payload_structuré, payload_index)``."""
        file_path = str(record.get("file_path") or "")
        title = str(record.get("title") or Path(file_path).name)
        institution = str(record.get("institution") or "IIT")
        sha256 = str(record.get("sha256") or "")
        document_id = str(record.get("document_id") or sha256[:12] or Path(file_path).stem[:12])
        source_url = str(record.get("source_url") or record.get("url") or Path(file_path).as_uri())

        extraction = extract_file(file_path, mime=record.get("mime"))
        cleaned = TextCleaner.clean(str(extraction.get("full_text") or ""))
        if len(cleaned) < 50:
            self.summary.documents_skipped_short += 1
            logger.info("Document ignoré (texte trop court): %s", title)
            return None

        metadata: Dict[str, Any] = {
            "document_id": document_id,
            "title": title,
            "etablissement": institution,
            "source_url": source_url,
            "sha256": sha256,
            "language": "fr",
        }
        chunks = self.chunker.chunk_document(
            cleaned,
            metadata,
            sections=extraction.get("sections") or [],
            pages=extraction.get("pages") or [],
        )
        structure = self.structurer.structure_document(cleaned, metadata)

        structured = StructuredPayload(
            document_id=document_id,
            source_url=source_url,
            etablissement=institution,
            title=title,
            extracted_at=utc_now(),
            entities=[entity.to_contract() for entity in structure.entities],
        )
        index = IndexPayload(
            document_id=document_id,
            source_url=source_url,
            etablissement=institution,
            title=title,
            chunks=[ChunkContract.from_chunker(chunk).model_dump(exclude_none=True) for chunk in chunks],
            graph=structure.graph,
        )

        self.summary.chunks += len(chunks)
        self.summary.entities += len(structure.entities)
        self.summary.entities_dropped += structure.dropped_count
        self.summary.entities_low_confidence += structure.low_confidence_count

        self._write_processed_record(
            document_id, source_url, institution, title, sha256,
            len(chunks), len(structure.entities), structure.source,
        )
        return structured.to_contract(), index.to_contract()

    def _write_processed_record(
        self,
        document_id: str,
        source_url: str,
        institution: str,
        title: str,
        sha256: str,
        chunk_count: int,
        entity_count: int,
        structuring_source: str,
    ) -> None:
        """Écrit une ligne d'audit par document (provenance + compteurs)."""
        path = self.output_dir / "processed_documents.jsonl"
        record = {
            "document_id": document_id,
            "source_url": source_url,
            "etablissement": institution,
            "title": title,
            "sha256": sha256,
            "extracted_at": utc_now(),
            "chunks": chunk_count,
            "entities": entity_count,
            "structuring_source": structuring_source,
        }
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")

    def process_all_files(self) -> List[Dict[str, Any]]:
        """Compatibilité : retourne les chunks JSONL de tous les documents.

        Pour un pipeline complet (structuration + publication), utiliser
        :meth:`run_full_pipeline`.
        """
        chunks: List[Dict[str, Any]] = []
        for record in self._load_records():
            try:
                extraction = extract_file(str(record["file_path"]), mime=record.get("mime"))
                cleaned = TextCleaner.clean(str(extraction.get("full_text") or ""))
                if len(cleaned) < 50:
                    continue
                metadata = {
                    "document_id": record.get("document_id") or str(record.get("sha256", ""))[:12],
                    "title": record.get("title") or "Document",
                    "etablissement": record.get("institution") or "IIT",
                }
                chunks.extend(self.chunker.chunk_document(
                    cleaned, metadata,
                    sections=extraction.get("sections") or [],
                    pages=extraction.get("pages") or [],
                ))
            except Exception as exc:
                logger.error("Extraction impossible pour %s: %s", record.get("file_path"), exc)
        return chunks

    # ------------------------------------------------------------------
    # Étape 6 — publication
    # ------------------------------------------------------------------
    def _get_publisher(self) -> StructuredPublisher:
        """Crée le publisher à la demande (dry-run déterminé à l'exécution)."""
        if self.publisher is None:
            self.publisher = StructuredPublisher(
                dry_run=self.dry_run,
                output_dir=str(self.output_dir),
            )
        return self.publisher

    # ------------------------------------------------------------------
    # Orchestration
    # ------------------------------------------------------------------
    async def run_full_pipeline(self) -> Dict[str, Any]:
        """Exécute le pipeline complet et écrit le résumé d'exécution."""
        logger.info("╔══════════════════════════════════════════╗")
        logger.info("║ SmartCampus Data Pipeline — exécution    ║")
        logger.info("╚══════════════════════════════════════════╝")
        log_event("INFO", "pipeline_start", dry_run=self.dry_run,
                  skip_crawl=self.skip_crawl, output_dir=str(self.output_dir))

        await self.run_crawler()
        records = self._load_records()
        self.summary.documents_seen = len(records)

        publisher = None
        try:
            publisher = self._get_publisher()
        except PublishError as exc:
            self.summary.errors.append(str(exc))
            logger.error("Publication impossible: %s", exc)

        for record in records:
            file_path = str(record.get("file_path") or "")
            try:
                payloads = self._process_record(record)
                if payloads is None:
                    continue
                self.summary.documents_processed += 1
                if publisher is not None:
                    try:
                        publisher.publish_document(*payloads)
                        self.summary.published_documents += 1
                    except PublishError as exc:
                        self.summary.publish_failures += 1
                        self.summary.errors.append(f"publish {record.get('document_id')}: {exc}")
                        logger.error("Publication échouée pour %s: %s", file_path, exc)
            except Exception as exc:
                self.summary.documents_failed += 1
                self.summary.errors.append(f"process {file_path}: {exc}")
                logger.exception("Traitement échoué pour %s: %s", file_path, exc)

        summary = self.summary.as_dict()
        summary["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        summary_path = self.output_dir / "pipeline_summary.json"
        with open(summary_path, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, ensure_ascii=False, indent=2)

        log_event("INFO", "pipeline_done", **{
            key: value for key, value in summary.items() if key != "errors"
        })
        logger.info("Résumé écrit dans %s", summary_path)
        return summary


def build_parser() -> argparse.ArgumentParser:
    """Interface CLI du runner."""
    parser = argparse.ArgumentParser(description="Pipeline complet de ingestion documentaire SmartCampus")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--skip-crawl", action="store_true", default=None,
                       help="ignore le crawl et traite les fichiers présents")
    group.add_argument("--crawl", action="store_true", help="force le crawl même si SKIP_CRAWL=true")
    dry_group = parser.add_mutually_exclusive_group()
    dry_group.add_argument("--dry-run", action="store_true", default=None,
                           help="écrit les charges utiles en JSONL au lieu d'appeler les services")
    dry_group.add_argument("--no-dry-run", action="store_true", help="force la publication HTTP")
    parser.add_argument("--output-dir", default=None, help="dossier de sortie (OUTPUT_DIR)")
    parser.add_argument("--raw-dir", default=None, help="dossier des documents bruts (SCRAPE_DIR)")
    parser.add_argument("--max-depth", type=int, default=None, help="profondeur maximale du crawl (défaut 6)")
    parser.add_argument("--max-documents", type=int, default=None, help="nombre maximum de documents")
    parser.add_argument("--structure-backend", choices=("auto", "llm", "fallback"), default=None,
                        help="mode de structuration")
    parser.add_argument("--healthcheck", action="store_true", help="vérifie que le CLI est opérationnel")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Point d'entrée ; code 1 si des erreurs ont été comptées."""
    args = build_parser().parse_args(argv)
    if args.healthcheck:
        print(json.dumps({"status": "UP", "service": "data-pipeline"}, ensure_ascii=False))
        return 0

    skip_crawl: Optional[bool] = None
    if args.skip_crawl:
        skip_crawl = True
    elif args.crawl:
        skip_crawl = False

    dry_run: Optional[bool] = None
    if args.dry_run:
        dry_run = True
    elif args.no_dry_run:
        dry_run = False

    runner = DataPipelineRunner(
        raw_data_dir=args.raw_dir,
        processed_output_dir=args.output_dir,
        skip_crawl=skip_crawl,
        dry_run=dry_run,
        max_depth=args.max_depth,
        max_documents=args.max_documents,
        structure_backend=args.structure_backend,
    )
    try:
        summary = asyncio.run(runner.run_full_pipeline())
    except KeyboardInterrupt:
        logger.warning("Interruption utilisateur")
        return 130
    except Exception as exc:
        logger.exception("Erreur fatale du pipeline: %s", exc)
        return 1

    failed = (
        summary["documents_failed"] + summary["publish_failures"]
        + summary["crawl_errors"] + len(summary["errors"])
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2), file=sys.stdout)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
