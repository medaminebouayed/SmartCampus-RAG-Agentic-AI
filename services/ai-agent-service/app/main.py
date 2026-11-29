"""
API FastAPI du service ai-agent-service.

Endpoints exposés :
- POST /agent/chat : exécution synchrone du graphe LangGraph.
- POST /agent/chat/stream : streaming SSE token-par-token de la réponse.
- WS   /ws/chat : chat WebSocket (auth à l'ouverture, erreurs en event).
- POST /audio/transcribe : STT faster-whisper.
- POST /audio/synthesize : TTS configurable.
- GET  /health/live, /health/ready, /metrics : observabilité.
- POST /rag/search : proxy rétrocompatible vers rag-service.

Toutes les erreurs suivent le format standard CONTRACTS.md section 7.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Optional

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from app.audio.whisper_stt import AudioValidationError, TTSError, TTSService, WhisperSTTService
from app.core.config import settings
from app.graph.agents import call_core_tool
from app.graph.state import initial_agent_state
from app.graph.workflow import invoke_agent, resume_agent
from app.rag.client import RagClient, RagServiceError

logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
logger = logging.getLogger("smartcampus.ai_agent")

app = FastAPI(title="SmartCampus AI Agent Service", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Services partagés
rag_client = RagClient()
stt_service = WhisperSTTService()

# Métriques Prometheus simples en mémoire (suffisant pour /metrics contrat).
_METRICS = {
    "requests_total": 0,
    "errors_total": 0,
    "latency_sum_seconds": 0.0,
    "latency_count": 0,
}


# ---------------------------------------------------------------------------
# Modèles API
# ---------------------------------------------------------------------------

class ActorModel(BaseModel):
    role: str = Field(default="V", description="V|C|E|R")
    user_id: Optional[int] = None
    session_token: Optional[str] = None


class ChatRequest(BaseModel):
    conversation_id: Optional[int] = 1
    message: str = Field(..., min_length=1, max_length=5000)
    actor: ActorModel = Field(default_factory=ActorModel)
    memory: dict[str, Any] = Field(default_factory=dict)
    # Reprise HITL optionnelle
    human_approval: Optional[dict[str, Any]] = None
    thread_id: Optional[str] = None


class RagSearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int = Field(default=6, ge=1, le=20)
    language: str = Field(default="fr")
    explain: bool = False
    conversation_id: Optional[int] = None


# ---------------------------------------------------------------------------
# Helpers erreurs / observabilité
# ---------------------------------------------------------------------------

def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "") or request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex}"


def error_payload(*, code: str, message: str, request_id: str, details: dict[str, Any] | None = None, status_code: int = 500) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "request_id": request_id,
        }
    }


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    """Ajoute request-id, mesure latence et compteurs Prometheus."""
    rid = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex}"
    request.state.request_id = rid
    start = time.perf_counter()
    _METRICS["requests_total"] += 1
    try:
        response = await call_next(request)
    except Exception as exc:  # pragma: no cover - filet de sécurité
        _METRICS["errors_total"] += 1
        logger.exception("Unhandled error: %s", exc)
        payload = error_payload(code="AI_500", message="Internal server error", request_id=rid)
        response = JSONResponse(status_code=500, content=payload)
    elapsed = time.perf_counter() - start
    _METRICS["latency_sum_seconds"] += elapsed
    _METRICS["latency_count"] += 1
    response.headers["X-Request-ID"] = rid
    if response.status_code >= 400:
        _METRICS["errors_total"] += 1
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    rid = _request_id(request)
    return JSONResponse(
        status_code=422,
        content=error_payload(code="AI_422", message="Validation error", request_id=rid, details={"errors": exc.errors()}, status_code=422),
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    rid = _request_id(request)
    detail = exc.detail if isinstance(exc.detail, dict) else {"detail": exc.detail}
    code = str(detail.get("code") or f"AI_{exc.status_code}")
    message = str(detail.get("message") or detail.get("detail") or "HTTP error")
    return JSONResponse(status_code=exc.status_code, content=error_payload(code=code, message=message, request_id=rid, details=detail, status_code=exc.status_code))


# ---------------------------------------------------------------------------
# Health / Metrics
# ---------------------------------------------------------------------------

@app.get("/health/live")
async def liveness_probe():
    """Liveness: aucune dépendance externe."""
    return {"status": "UP", "service": settings.SERVICE_NAME}


@app.get("/health/ready")
async def readiness_probe():
    """Readiness: vérifie réellement les dépendances critiques."""
    checks: dict[str, Any] = {}
    ok = True

    # RAG service
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=1.5)) as client:
            resp = await client.get(f"{settings.RAG_SERVICE_URL.rstrip('/')}/health/ready")
        checks["rag_service"] = {"status": resp.status_code, "ok": resp.status_code < 400}
        if resp.status_code >= 400:
            ok = False
    except Exception as exc:
        checks["rag_service"] = {"ok": False, "error": str(exc)}
        ok = False

    # Core backend (outil interne) - health si exposé, sinon on marque unknown mais pas bloquant en dev
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=1.5)) as client:
            resp = await client.get(f"{settings.CORE_BACKEND_URL.rstrip('/')}/health/live")
        checks["core_backend"] = {"status": resp.status_code, "ok": resp.status_code < 400}
        if resp.status_code >= 400:
            ok = False
    except Exception as exc:
        checks["core_backend"] = {"ok": False, "error": str(exc)}
        ok = False

    # LLM local : le serveur Ollama doit répondre (le modèle est téléchargé par
    # ollama-init). On sonde /api/tags, sans consommer de génération.
    if settings.LLM_ENABLED:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=1.5)) as client:
                resp = await client.get(f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/tags")
            checks["ollama"] = {"status": resp.status_code, "ok": resp.status_code < 400}
            if resp.status_code >= 400:
                ok = False
        except Exception as exc:
            checks["ollama"] = {"ok": False, "error": str(exc)}
            ok = False
    else:
        checks["ollama"] = {"status": "DISABLED", "ok": True}

    status_code = 200 if ok else 503
    return JSONResponse(status_code=status_code, content={"status": "READY" if ok else "NOT_READY", "service": settings.SERVICE_NAME, "checks": checks})


@app.get("/metrics")
async def metrics():
    """Expose des compteurs Prometheus minimaux."""
    avg = (_METRICS["latency_sum_seconds"] / _METRICS["latency_count"]) if _METRICS["latency_count"] else 0.0
    lines = [
        "# HELP ai_agent_requests_total Total requests",
        "# TYPE ai_agent_requests_total counter",
        f"ai_agent_requests_total {_METRICS['requests_total']}",
        "# HELP ai_agent_errors_total Total errors",
        "# TYPE ai_agent_errors_total counter",
        f"ai_agent_errors_total {_METRICS['errors_total']}",
        "# HELP ai_agent_request_latency_seconds_avg Average request latency",
        "# TYPE ai_agent_request_latency_seconds_avg gauge",
        f"ai_agent_request_latency_seconds_avg {avg:.6f}",
    ]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


# ---------------------------------------------------------------------------
# Agent chat
# ---------------------------------------------------------------------------

def _build_initial_state(req: ChatRequest, request_id: str) -> dict[str, Any]:
    actor = req.actor.model_dump() if req.actor else {"role": "V"}
    role = str(actor.get("role") or "V").upper()
    if role not in {"V", "C", "E", "R"}:
        role = "V"
    actor["role"] = role
    state = initial_agent_state(
        request_id=request_id,
        message=req.message,
        conversation_id=req.conversation_id,
        actor=actor,  # type: ignore[arg-type]
        memory=req.memory,
    )
    if req.human_approval:
        state["human_approval"] = {**state.get("human_approval", {}), **req.human_approval}
    return state


@app.post("/agent/chat")
async def chat_with_agent(req: ChatRequest, request: Request):
    """Exécute le graphe LangGraph et retourne la réponse finale."""
    rid = _request_id(request)
    state = _build_initial_state(req, rid)
    thread_id = req.thread_id or str(req.conversation_id or rid)
    config = {"configurable": {"thread_id": thread_id}}
    try:
        if req.human_approval and req.human_approval.get("approved") is not None:
            # Reprise HITL si thread en attente.
            try:
                final_state = await resume_agent(req.human_approval, config=config)
            except Exception:
                final_state = await invoke_agent(state, config=config)
        else:
            final_state = await invoke_agent(state, config=config)
    except Exception as exc:
        logger.exception("Agent execution failed: %s", exc)
        return JSONResponse(status_code=500, content=error_payload(code="AI_AGENT_500", message="Agent execution failed", request_id=rid, details={"error": str(exc)}))

    return {
        "request_id": rid,
        "conversation_id": req.conversation_id,
        "response": final_state.get("final_response", ""),
        "sources": final_state.get("sources", []),
        "language_detected": final_state.get("detected_language", "fr"),
        "intent_detected": final_state.get("intent", "unknown"),
        "recommendations": final_state.get("recommendations", []),
        "human_approval": final_state.get("human_approval", {}),
        "grounded": final_state.get("grounded", False),
        "errors": final_state.get("errors", []),
    }


@app.post("/agent/chat/stream")
async def chat_stream(req: ChatRequest, request: Request):
    """SSE token-par-token. Le graphe est exécuté puis la réponse est streamée."""
    rid = _request_id(request)
    state = _build_initial_state(req, rid)
    thread_id = req.thread_id or str(req.conversation_id or rid)
    config = {"configurable": {"thread_id": thread_id}}

    async def event_gen():
        try:
            yield f"event: start\ndata: {json.dumps({'request_id': rid})}\n\n"
            final_state = await invoke_agent(state, config=config)
            text = str(final_state.get("final_response") or "")
            # Streaming token-par-token (ou chunk par chunk) pour SSE.
            for token in re_split_tokens(text):
                yield f"event: token\ndata: {json.dumps({'token': token}, ensure_ascii=False)}\n\n"
                await asyncio.sleep(0)
            payload = {
                "request_id": rid,
                "response": text,
                "sources": final_state.get("sources", []),
                "intent_detected": final_state.get("intent", "unknown"),
                "language_detected": final_state.get("detected_language", "fr"),
                "grounded": final_state.get("grounded", False),
            }
            yield f"event: done\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        except Exception as exc:
            logger.exception("SSE stream failed: %s", exc)
            err = error_payload(code="AI_STREAM_500", message="Streaming failed", request_id=rid, details={"error": str(exc)})
            yield f"event: error\ndata: {json.dumps(err, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Request-ID": rid})


def re_split_tokens(text: str) -> list[str]:
    """Découpe simple en tokens/espaces pour streaming SSE."""
    import re
    if not text:
        return []
    parts = re.findall(r"\S+\s*", text)
    return parts or [text]


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------

@app.websocket("/ws/chat")
async def websocket_chat(ws: WebSocket):
    """WebSocket chat. Auth à l'ouverture via token query/header."""
    await ws.accept()
    request_id = f"req_{uuid.uuid4().hex}"
    try:
        # Auth à l'ouverture (DOCX §3.3) — deux modes :
        #   1) appels de service : X-Internal-Token (jamais exposé au navigateur) ;
        #   2) clients navigateurs : ?token=<JWT access ou session visiteur>,
        #      validé par le core-backend via l'outil interne "validate_actor".
        token = (
            ws.query_params.get("token")
            or ws.headers.get("x-internal-token")
            or ws.headers.get("authorization", "").removeprefix("Bearer ").strip()
        )
        secret_interne = settings.INTERNAL_SERVICE_TOKEN
        est_interne = bool(secret_interne and token == secret_interne)
        est_client = bool(token and not est_interne)
        if secret_interne and not token:
            await ws.send_json({"event": "error", "data": error_payload(code="AI_WS_401", message="Unauthorized websocket", request_id=request_id, status_code=401)})
            await ws.close(code=4401)
            return
        if est_client:
            validation = await call_core_tool("validate_actor", {}, {"role": "V", "session_token": token})
            if not validation.get("ok"):
                await ws.send_json({"event": "error", "data": error_payload(code="AI_WS_401", message="Invalid session or token", request_id=request_id, status_code=401)})
                await ws.close(code=4401)
                return

        await ws.send_json({"event": "ready", "data": {"request_id": request_id}})
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except Exception:
                msg = {"message": raw}
            message = str(msg.get("message") or "").strip()
            if not message:
                await ws.send_json({"event": "error", "data": error_payload(code="AI_WS_422", message="Message vide", request_id=request_id, status_code=422)})
                continue
            acteur = dict(msg.get("actor") or {"role": "V"})
            # Le token du client est transmis au core-backend pour le scoping RBAC.
            if est_client:
                acteur["session_token"] = token
            req = ChatRequest(
                conversation_id=msg.get("conversation_id"),
                message=message,
                actor=ActorModel(**acteur),
                memory=msg.get("memory") or {},
                human_approval=msg.get("human_approval"),
                thread_id=msg.get("thread_id"),
            )
            state = _build_initial_state(req, request_id)
            thread_id = req.thread_id or str(req.conversation_id or request_id)
            final_state = await invoke_agent(state, config={"configurable": {"thread_id": thread_id}})
            await ws.send_json({
                "event": "message",
                "data": {
                    "request_id": request_id,
                    "response": final_state.get("final_response", ""),
                    "sources": final_state.get("sources", []),
                    "intent_detected": final_state.get("intent", "unknown"),
                    "language_detected": final_state.get("detected_language", "fr"),
                    "human_approval": final_state.get("human_approval", {}),
                },
            })
    except WebSocketDisconnect:
        logger.info("WebSocket disconnected: %s", request_id)
    except Exception as exc:
        logger.exception("WebSocket error: %s", exc)
        try:
            await ws.send_json({"event": "error", "data": error_payload(code="AI_WS_500", message="WebSocket error", request_id=request_id, details={"error": str(exc)})})
        except Exception:
            pass
        try:
            await ws.close(code=1011)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------------

@app.post("/audio/transcribe")
async def transcribe_audio(file: UploadFile = File(...), request: Request = None):
    """Transcription STT avec validation taille/MIME/durée."""
    rid = _request_id(request) if request else f"req_{uuid.uuid4().hex}"
    content = await file.read()
    try:
        result = stt_service.transcribe(content, filename=file.filename or "audio.wav", content_type=file.content_type)
        return {
            "request_id": rid,
            "text": result.text,
            "detected_language": result.language,
            "confidence": result.confidence,
            "normalized_text": result.normalized_text,
            "duration_seconds": result.duration_seconds,
            "provider": result.provider,
        }
    except AudioValidationError as exc:
        return JSONResponse(status_code=400, content=error_payload(code="AUDIO_400", message=str(exc), request_id=rid))
    except Exception as exc:
        logger.exception("STT failed: %s", exc)
        return JSONResponse(status_code=503, content=error_payload(code="AUDIO_STT_UNAVAILABLE", message="Service STT indisponible", request_id=rid, details={"error": str(exc)}))


@app.post("/audio/synthesize")
async def synthesize_speech(text: str = Form(...), lang: str = Form("fr"), request: Request = None):
    """TTS : retourne l'audio en succès, ou une erreur HTTP explicite en échec."""
    rid = _request_id(request) if request else f"req_{uuid.uuid4().hex}"
    try:
        result = TTSService.synthesize(text=text, lang=lang)
    except TTSError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(
                code=exc.code,
                message=exc.message,
                request_id=rid,
                details=exc.details,
                status_code=exc.status_code,
            ),
            headers={"X-Request-ID": rid},
        )
    except Exception as exc:
        logger.exception("TTS failed: %s", exc)
        return JSONResponse(
            status_code=503,
            content=error_payload(
                code="AUDIO_TTS_UNAVAILABLE",
                message="Service TTS indisponible.",
                request_id=rid,
                details={"error": str(exc)},
                status_code=503,
            ),
            headers={"X-Request-ID": rid},
        )

    if not result.audio_bytes:
        return JSONResponse(
            status_code=502,
            content=error_payload(
                code="AUDIO_TTS_EMPTY_OUTPUT",
                message="Le provider TTS a retourné un audio vide.",
                request_id=rid,
                details={"provider": result.provider},
                status_code=502,
            ),
            headers={"X-Request-ID": rid, "X-TTS-Provider": result.provider},
        )

    headers = {"X-Request-ID": rid, "X-TTS-Provider": result.provider}
    return Response(content=result.audio_bytes, media_type=result.media_type, headers=headers)


# ---------------------------------------------------------------------------
# RAG proxy rétrocompatible
# ---------------------------------------------------------------------------

@app.post("/rag/search")
async def rag_search_proxy(req: RagSearchRequest, request: Request):
    """Proxy rétrocompatible vers rag-service. Aucune donnée locale inventée."""
    rid = _request_id(request)
    try:
        data = await rag_client.search_proxy(req.model_dump())
        return {"request_id": rid, **data}
    except RagServiceError as exc:
        return JSONResponse(status_code=503, content=error_payload(code="RAG_UNAVAILABLE", message="RAG service unavailable", request_id=rid, details={"error": str(exc)}))
