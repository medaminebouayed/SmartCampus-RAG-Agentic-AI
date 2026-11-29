"""Supervision réelle : journal d'audit, connectivité et métriques processus."""

from __future__ import annotations

import logging
import threading
import time

import httpx
import psutil
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.deps import require_roles
from app.core.config import settings
from app.core.logging import journaliser
from app.db.base import get_db
from app.db.models import AuditLog
from app.schemas.stats import AdminAgentStatusResponse

router = APIRouter(prefix="/admin", tags=["Supervision (Responsable)"])

_DEMARRAGE = time.monotonic()


@router.get("/logs", summary="Consulter le journal d'audit réel (Responsable)")
async def get_system_logs(
    level: str = "INFO",
    limit: int = 50,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    """Lit les entrées persistées dans `audit_logs` (aucune ligne fabriquée)."""
    limite = max(1, min(int(limit), 500))
    resultat = await db.execute(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limite)
    )
    entrees = []
    for ligne in resultat.scalars().all():
        detail = ligne.detail or {}
        niveau = str(detail.get("level", "INFO")).upper() if isinstance(detail, dict) else "INFO"
        if niveau != level.upper():
            continue
        entrees.append({
            "timestamp": ligne.created_at.isoformat() if ligne.created_at else None,
            "level": niveau,
            "service": detail.get("service", "core-backend") if isinstance(detail, dict) else "core-backend",
            "message": ligne.action,
            "request_id": ligne.request_id,
        })
    return {"total": len(entrees), "logs": entrees}


async def _ping(url: str, timeout: float = 2.0) -> tuple[bool, float]:
    debut = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            reponse = await client.get(url)
            return reponse.status_code < 500, (time.monotonic() - debut) * 1000
    except Exception as exc:  # pragma: no cover - dépend de l'infrastructure
        journaliser(logging.WARNING, "supervision_indisponible", url=url, raison=str(exc))
        return False, (time.monotonic() - debut) * 1000


@router.get("/agents/status", response_model=AdminAgentStatusResponse, summary="Supervision des agents IA (Responsable)")
async def get_agents_status(entity=Depends(require_roles("R"))):
    """Sonde réellement Ollama, rag-service et ai-agent-service."""
    ollama_ok, latency = await _ping(f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/tags")
    rag_ok, _ = await _ping(f"{settings.RAG_SERVICE_URL.rstrip('/')}/health/live")
    agent_ok, _ = await _ping(f"{settings.AI_AGENT_SERVICE_URL.rstrip('/')}/health/live")
    sain = ollama_ok and rag_ok and agent_ok
    return AdminAgentStatusResponse(
        status="HEALTHY" if sain else "DEGRADED",
        llm_connected=ollama_ok,
        rag_qdrant_connected=rag_ok,
        whisper_available=agent_ok,
        latency_ms=round(latency, 2),
    )


@router.get("/metrics", summary="Métriques système réelles (Responsable)")
async def get_system_metrics(entity=Depends(require_roles("R"))):
    return {
        "cpu_usage_percent": round(psutil.cpu_percent(interval=None), 2),
        "ram_usage_percent": round(psutil.virtual_memory().percent, 2),
        "active_threads": threading.active_count(),
        "uptime_seconds": round(time.monotonic() - _DEMARRAGE, 2),
    }
