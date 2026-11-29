"""Publication des résultats vers core-backend et rag-service (contrats §2 et §3).

Deux endpoints internes sont appelés :

* ``POST http://core-backend:8000/api/v1/internal/structured/upsert`` ;
* ``POST http://rag-service:8002/internal/index``.

Les deux sont protégés par ``X-Internal-Token`` (``INTERNAL_SERVICE_TOKEN``).
La classe :class:`StructuredPublisher` applique des retries avec backoff, des
timeouts, des journaux JSON structurés sur stderr et **ne masque aucune erreur**
: un échec définitif lève :class:`PublishError`.

Le mode ``--dry-run`` écrit les charges utiles dans des fichiers JSONL locaux,
ce qui permet de tester tout le pipeline sans aucun service externe.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

import requests

from structurer.models import IndexPayload, StructuredPayload

logger = logging.getLogger("smartcampus.publisher")

DEFAULT_CORE_URL = "http://core-backend:8000"
DEFAULT_RAG_URL = "http://rag-service:8002"
STRUCTURED_PATH = "/api/v1/internal/structured/upsert"
INDEX_PATH = "/internal/index"


class PublishError(RuntimeError):
    """Erreur définitive de publication (HTTP, réseau ou configuration)."""

    def __init__(self, message: str, status: Optional[int] = None, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body


def log_event(level: str, event: str, **fields: Any) -> None:
    """Écrit un journal JSON ligne par ligne (stdout reste libre pour le résumé)."""
    record = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "level": level,
        "service": "data-pipeline",
        "event": event,
        "request_id": fields.pop("request_id", f"req_{uuid.uuid4().hex[:12]}"),
        **fields,
    }
    print(json.dumps(record, ensure_ascii=False, separators=(",", ":")), file=sys.stderr, flush=True)


class StructuredPublisher:
    """Publie entités et chunks/graph avec retries et journalisation structurée."""

    def __init__(
        self,
        token: Optional[str] = None,
        core_url: Optional[str] = None,
        rag_url: Optional[str] = None,
        timeout: int = 20,
        retries: int = 3,
        backoff_base: float = 0.5,
        dry_run: bool = False,
        output_dir: Optional[str] = None,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.token = token or os.environ.get("INTERNAL_SERVICE_TOKEN", "")
        self.core_url = (core_url or os.environ.get("CORE_BACKEND_URL") or DEFAULT_CORE_URL).rstrip("/")
        self.rag_url = (rag_url or os.environ.get("RAG_SERVICE_URL") or DEFAULT_RAG_URL).rstrip("/")
        self.timeout = timeout
        self.retries = retries
        self.backoff_base = backoff_base
        self.dry_run = dry_run
        self.output_dir = Path(output_dir or os.environ.get("OUTPUT_DIR") or "./data/processed").resolve()
        self.session = session or requests.Session()
        self.structured_path = self.output_dir / "structured_entities.jsonl"
        self.index_path = self.output_dir / "rag_index.jsonl"

        if not self.dry_run and not self.token:
            raise PublishError("INTERNAL_SERVICE_TOKEN est absent : publication HTTP impossible")
        if not self.dry_run:
            self.output_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------
    def _post(self, url: str, payload: Dict[str, Any], label: str) -> Dict[str, Any]:
        """POST JSON avec retries sur 429/5xx et erreurs réseau."""
        request_id = f"req_{uuid.uuid4().hex[:12]}"
        headers = {
            "Content-Type": "application/json",
            "X-Internal-Token": self.token,
            "X-Request-ID": request_id,
        }
        last_error: Optional[str] = None
        last_status: Optional[int] = None
        last_body = ""

        for attempt in range(1, self.retries + 1):
            try:
                response = self.session.post(url, json=payload, headers=headers, timeout=self.timeout)
                last_status = response.status_code
                last_body = response.text[:1000]
                if response.status_code == 200:
                    try:
                        body = response.json()
                    except ValueError as exc:
                        raise PublishError(f"{label}: réponse 200 non-JSON", 200, last_body) from exc
                    log_event("INFO", "publish_success", event_type=label, url=url,
                              status=200, attempt=attempt, request_id=request_id)
                    return body

                # 409 DOC_002 : hash déjà connu ; ce n'est pas un bug mais on le trace.
                if response.status_code == 409:
                    log_event("WARNING", "publish_duplicate", event_type=label, url=url,
                              status=409, attempt=attempt, request_id=request_id, body=last_body)
                    return {"duplicate": True, "status": 409, "body": last_body}

                if response.status_code < 500 and response.status_code != 429:
                    raise PublishError(
                        f"{label}: erreur client HTTP {response.status_code}: {last_body}",
                        response.status_code, last_body,
                    )

                last_error = f"HTTP {response.status_code}: {last_body}"
            except PublishError:
                raise
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {exc}"

            if attempt < self.retries:
                delay = self.backoff_base * (2 ** (attempt - 1)) + random.uniform(0.0, 0.2)
                log_event("WARNING", "publish_retry", event_type=label, url=url,
                          attempt=attempt, delay=round(delay, 3), error=last_error,
                          request_id=request_id)
                time.sleep(delay)

        log_event("ERROR", "publish_failure", event_type=label, url=url,
                  status=last_status, attempts=self.retries, error=last_error,
                  body=last_body, request_id=request_id)
        raise PublishError(
            f"{label}: échec après {self.retries} tentative(s) ({last_error})",
            last_status, last_body,
        )

    # ------------------------------------------------------------------
    # Dry-run local
    # ------------------------------------------------------------------
    def _dry_run_write(self, path: Path, payload: Dict[str, Any]) -> None:
        """Écrit une charge utile en JSONL local (mode hors-ligne)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")

    # ------------------------------------------------------------------
    # API publique
    # ------------------------------------------------------------------
    def publish_structured(self, payload: Union[Dict[str, Any], StructuredPayload]) -> Dict[str, Any]:
        """Envoie les entités au contrat section 2 (ou les écrit en dry-run)."""
        body = payload.to_contract() if isinstance(payload, StructuredPayload) else payload
        if self.dry_run:
            self._dry_run_write(self.structured_path, body)
            log_event("INFO", "dry_run_structured", document_id=body.get("document_id"),
                      entities=len(body.get("entities", [])), path=str(self.structured_path))
            return {"mode": "dry-run", "document_id": body.get("document_id"),
                    "entities": len(body.get("entities", []))}
        return self._post(f"{self.core_url}{STRUCTURED_PATH}", body, "structured_upsert")

    def publish_index(self, payload: Union[Dict[str, Any], IndexPayload]) -> Dict[str, Any]:
        """Envoie chunks + graphe au contrat section 3 (ou les écrit en dry-run)."""
        body = payload.to_contract() if isinstance(payload, IndexPayload) else payload
        if self.dry_run:
            self._dry_run_write(self.index_path, body)
            log_event("INFO", "dry_run_index", document_id=body.get("document_id"),
                      chunks=len(body.get("chunks", [])), path=str(self.index_path))
            return {"mode": "dry-run", "document_id": body.get("document_id"),
                    "chunks": len(body.get("chunks", []))}
        return self._post(f"{self.rag_url}{INDEX_PATH}", body, "rag_index")

    def publish_document(
        self,
        structured: Union[Dict[str, Any], StructuredPayload],
        index: Union[Dict[str, Any], IndexPayload],
    ) -> Dict[str, Any]:
        """Publie les deux contrats d'un document en tentant les deux appels.

        Si l'un des deux échoue, l'autre est quand même tenté puis une erreur
        agrégée est levée : le runner peut ainsi compter précisément les échecs.
        """
        errors: List[str] = []
        results: Dict[str, Any] = {}
        for name, call, payload in (
            ("structured", self.publish_structured, structured),
            ("index", self.publish_index, index),
        ):
            try:
                results[name] = call(payload)
            except PublishError as exc:
                errors.append(f"{name}: {exc}")
        if errors:
            raise PublishError(" | ".join(errors))
        return results


def _iter_jsonl(path: Path) -> Iterable[Dict[str, Any]]:
    """Lit un fichier JSONL en ignorant les lignes vides."""
    with open(path, "r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise PublishError(f"{path}:{line_number}: JSON invalide: {exc}") from exc


def build_parser() -> argparse.ArgumentParser:
    """Définit l'interface CLI du publisher."""
    parser = argparse.ArgumentParser(
        description="Publie les entités et chunks du pipeline SmartCampus"
    )
    parser.add_argument("--dry-run", action="store_true", help="écrit des JSONL locaux au lieu d'appeler les services")
    parser.add_argument("--output-dir", default=None, help="dossier des fichiers JSONL en dry-run")
    parser.add_argument("--structured-file", default=None, help="JSONL de payloads structurés à publier")
    parser.add_argument("--index-file", default=None, help="JSONL de payloads d'indexation à publier")
    parser.add_argument("--core-url", default=None, help="URL de base de core-backend")
    parser.add_argument("--rag-url", default=None, help="URL de base de rag-service")
    parser.add_argument("--timeout", type=int, default=20, help="timeout HTTP en secondes")
    parser.add_argument("--retries", type=int, default=3, help="nombre maximum de tentatives")
    parser.add_argument("--healthcheck", action="store_true", help="vérifie la configuration sans réseau")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Point d'entrée CLI ; retourne 0 en succès, 1 en échec configuré."""
    args = build_parser().parse_args(argv)
    try:
        publisher = StructuredPublisher(
            dry_run=args.dry_run,
            output_dir=args.output_dir,
            core_url=args.core_url,
            rag_url=args.rag_url,
            timeout=args.timeout,
            retries=args.retries,
        )
    except PublishError as exc:
        log_event("ERROR", "configuration_error", error=str(exc))
        return 1

    if args.healthcheck:
        log_event("INFO", "healthcheck_ok", dry_run=args.dry_run,
                  core_url=publisher.core_url, rag_url=publisher.rag_url)
        return 0

    try:
        if args.structured_file:
            for payload in _iter_jsonl(Path(args.structured_file)):
                publisher.publish_structured(payload)
        if args.index_file:
            for payload in _iter_jsonl(Path(args.index_file)):
                publisher.publish_index(payload)
    except PublishError as exc:
        log_event("ERROR", "cli_publish_failure", error=str(exc), status=exc.status)
        return 1

    log_event("INFO", "cli_done", structured_file=args.structured_file, index_file=args.index_file)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
