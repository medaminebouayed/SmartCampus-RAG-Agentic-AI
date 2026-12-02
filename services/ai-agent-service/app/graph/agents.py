"""
Nœuds LangGraph du superviseur SmartCampus.

Ce module implémente les nœuds métier du graphe :
- détection langue, extraction profil, routage intention
- RAG, dialogue direct, orientation, préinscription, QCM, affectation, RDV, escalade
- génération de réponse et self-check

Les nœuds qui effectuent des actions officielles ou des lectures métier passent
par le core-backend via POST /api/v1/internal/agent/tool (CONTRACTS.md section 5).
Le RAG passe par rag-service via RagClient (section 4).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.graph.state import AgentState
from app.nlp.dialect_detector import DialectDetector
from app.nlp.prompts import (
    GROUNDED_ANSWER_PROMPT,
    PROFILE_EXTRACTION_PROMPT,
    get_system_prompt,
    safe_format,
)
from app.llm.ollama_client import OllamaClient, OllamaError
from app.rag.client import RagClient, RagServiceError

logger = logging.getLogger("smartcampus.agents")


# ---------------------------------------------------------------------------
# Clients partagés (injectables pour tests)
# ---------------------------------------------------------------------------

rag_client = RagClient()
llm_client = OllamaClient()


async def _llm_grounded_answer(state: AgentState) -> str | None:
    """Génère une réponse avec le LLM local, strictement limitée au contexte RAG.

    Retourne ``None`` si le LLM est désactivé, indisponible ou si la réponse
    contient un chiffre absent du contexte (garde-fou anti-invention). Dans ce
    cas, le nœud de génération utilise la réponse déterministe prudente.
    """
    if not settings.LLM_ENABLED:
        return None
    context = str(state.get("rag_context") or "")
    if not context:
        return None
    lang = str(state.get("detected_language") or "fr")
    prompt = GROUNDED_ANSWER_PROMPT.format(
        system_prompt=get_system_prompt(lang),
        context=context[:6000],
        question=_last_user_message(state),
        profile=json.dumps(state.get("candidate_profile") or {}, ensure_ascii=False),
        language=lang,
    )
    try:
        reponse = await llm_client.generate(prompt, system=get_system_prompt(lang))
    except OllamaError as exc:
        logger.warning("Génération LLM indisponible, fallback deterministe : %s", exc)
        return None

    # Garde-fou : aucun chiffre officiel qui n'apparaît pas dans les preuves.
    chiffres = re.findall(r"\b\d+(?:[.,]\d+)?\s*(?:dt|dinars?|%|ans?|mois|crédits?)\b", reponse.lower())
    contexte_bas = context.lower()
    for occurrence in chiffres:
        nombre = re.match(r"\d+(?:[.,]\d+)?", occurrence)
        if nombre and nombre.group(0) not in contexte_bas:
            logger.warning("Chiffre non sourcé (%s) supprimé de la réponse LLM", occurrence)
            return None
    return reponse


def _ajouter_sources(reponse: str, sources: list[dict[str, Any]]) -> str:
    """Ajoute des citations explicites si le LLM ne l'a pas déjà fait."""
    if not sources:
        return reponse
    deja = "[source:" in reponse.lower()
    if deja:
        return reponse
    etiquettes = [
        f"[Source: {s.get('title') or s.get('document_id') or 'Source'}]"
        for s in sources[:3]
    ]
    return f"{reponse.strip()}\n\nSources : {' '.join(etiquettes)}"


async def call_core_tool(tool: str, arguments: dict[str, Any], actor: dict[str, Any]) -> dict[str, Any]:
    """
    Appelle le core-backend interne pour une action/outillage métier.

    Contrat (section 5) :
    POST /api/v1/internal/agent/tool
    Header: X-Internal-Token
    Body: {tool, arguments, actor}
    """
    url = f"{settings.CORE_BACKEND_URL.rstrip('/')}/api/v1/internal/agent/tool"
    headers = {"X-Internal-Token": settings.INTERNAL_SERVICE_TOKEN}
    payload = {"tool": tool, "arguments": arguments, "actor": actor}
    timeout = httpx.Timeout(settings.HTTP_TIMEOUT_SECONDS, connect=settings.HTTP_CONNECT_TIMEOUT_SECONDS)
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, json=payload, headers=headers)
    if resp.status_code >= 400:
        logger.warning("Core tool error %s: %s", resp.status_code, resp.text[:300])
        return {"ok": False, "result": None, "error": {"status": resp.status_code, "body": resp.text[:500]}}
    data = resp.json()
    if not isinstance(data, dict):
        return {"ok": False, "result": None, "error": {"message": "Invalid core response"}}
    return data


def _last_user_message(state: AgentState) -> str:
    msgs = state.get("messages") or []
    for msg in reversed(msgs):
        if msg.get("role") == "user":
            return str(msg.get("content") or "")
    return ""


def _merge_profile(existing: dict[str, Any], extracted: dict[str, Any]) -> dict[str, Any]:
    """Fusionne un profil extrait sans écraser les valeurs existantes par du vide."""
    merged = dict(existing or {})
    for k, v in (extracted or {}).items():
        if v is None:
            continue
        if isinstance(v, str) and not v.strip():
            continue
        if isinstance(v, list) and not v:
            continue
        merged[k] = v
    return merged


def _heuristic_profile_extract(text: str) -> dict[str, Any]:
    """Extraction heuristique offline (fallback sans LLM)."""
    t = text.lower()
    profile: dict[str, Any] = {"interests": [], "missing_fields": []}
    if any(w in t for w in ["informatique", "software", "ia", "data", "programmation"]):
        profile["interests"].append("informatique")
    if any(w in t for w in ["gestion", "business", "marketing", "finance", "comptabilité", "comptabilite"]):
        profile["interests"].append("gestion")
    if any(w in t for w in ["mécanique", "mecanique", "civil", "électrique", "electrique"]):
        profile["interests"].append("ingenierie")
    bac_match = re.search(r"\bbac\s*(math|info|informatique|technique|sciences|eco|éco|lettres)?", t)
    if bac_match:
        profile["bac_type"] = bac_match.group(0).strip()
    year_match = re.search(r"\b(20\d{2})\b", t)
    if year_match:
        profile["bac_year"] = year_match.group(1)
    if "iit" in t:
        profile["preferred_campus"] = "IIT"
    if "isb" in t:
        profile["preferred_campus"] = "ISB"
    for field in ["bac_type", "interests", "career_goal"]:
        val = profile.get(field)
        if val is None or val == []:
            profile["missing_fields"].append(field)
    profile["confidence"] = 0.55 if profile["interests"] or profile.get("bac_type") else 0.25
    return profile


def _classify_intent(text: str, profile: dict[str, Any]) -> tuple[str, float]:
    """Classification d'intention heuristique robuste (offline/testable)."""
    t = (text or "").lower()
    rules = [
        ("greeting", ["bonjour", "salut", "3aslema", "aslema", "bonsoir", "hello", "ahla"]),
        ("escalate_human", ["humain", "agent humain", "responsable", "conseiller", "réclamation", "plainte"]),
        ("preregistration", ["préinscription", "preinscription", "inscrire", "inscription", "candidater", "dossier"]),
        ("appointment", ["rendez-vous", "rdv", "rendez vous", "entretien", "appointment"]),
        ("assignment", ["affecter", "affectation", "assigner", "enseignant référent", "enseignant referent"]),
        ("qcm", ["qcm", "quiz", "test d'orientation", "test orientation"]),
        ("orientation", ["orientation", "conseil", "recommande", "quel parcours", "mieux pour moi", "je hesite", "j'hésite"]),
        ("info_programme", ["formation", "programme", "frais", "tarif", "prix", "admission", "département", "departement", "cours", "matiere", "matière"]),
    ]
    for intent, kws in rules:
        if any(kw in t for kw in kws):
            return intent, 0.9 if intent != "info_programme" else 0.8
    # Si profil incomplet et question ouverte, favoriser orientation.
    missing = profile.get("missing_fields") or []
    if missing:
        return "orientation", 0.55
    return "info_programme", 0.45


def _needs_human_approval(intent: str, state: AgentState) -> Optional[dict[str, Any]]:
    """Détermine si une interruption humaine est requise avant action officielle."""
    approval = state.get("human_approval") or {}
    if approval.get("approved") is True:
        return None
    if intent == "preregistration":
        return {
            "required": True,
            "action": "confirm_preregistration",
            "reason": "La préinscription est une action officielle et nécessite une validation humaine.",
            "payload": {"candidate_profile": state.get("candidate_profile", {})},
        }
    if intent == "appointment" and any(w in _last_user_message(state).lower() for w in ["confirmer", "valider", "annuler", "reporter"]):
        return {
            "required": True,
            "action": "validate_appointment_outcome",
            "reason": "La confirmation/issue d'un rendez-vous nécessite une validation humaine.",
            "payload": {"appointment": state.get("appointment", {})},
        }
    if intent == "orientation" and state.get("recommendations"):
        return {
            "required": True,
            "action": "validate_recommendations",
            "reason": "Les recommandations officielles doivent être validées par un humain avant confirmation.",
            "payload": {"recommendations": state.get("recommendations", [])},
        }
    return None


# ---------------------------------------------------------------------------
# Nœuds du graphe
# ---------------------------------------------------------------------------

async def detect_language_node(state: AgentState) -> dict[str, Any]:
    """Détecte la langue et normalise le message utilisateur."""
    text = _last_user_message(state)
    result = DialectDetector.detect(text)
    normalized = DialectDetector.normalize_for_rag(text) if result.language in {"tn", "arabizi"} else DialectDetector.normalize(text)
    return {
        "detected_language": result.language,
        "language_confidence": result.confidence,
        "normalized_message": normalized,
        "memory": {**(state.get("memory") or {}), "code_switched": result.code_switched},
    }


async def profile_extractor_node(state: AgentState) -> dict[str, Any]:
    """Extrait/met à jour le profil candidat de façon incrémentale."""
    text = _last_user_message(state)
    current = state.get("candidate_profile") or {}
    extracted = _heuristic_profile_extract(text)
    # On conserve aussi la langue préférée détectée.
    extracted["language_preference"] = state.get("detected_language", "fr")
    merged = _merge_profile(current, extracted)
    # recalcul missing fields
    missing = []
    for field in ["bac_type", "interests", "career_goal"]:
        val = merged.get(field)
        if not val:
            missing.append(field)
    merged["missing_fields"] = missing
    return {"candidate_profile": merged}


async def profile_persistence_node(state: AgentState) -> dict[str, Any]:
    """Persiste le profil candidat dans la base via core-backend (rôle C uniquement)."""
    actor = state.get("actor") or {}
    if actor.get("role") != "C":
        return {}  # Seuls les candidats authentifiés peuvent persister leur profil
    
    profile = state.get("candidate_profile") or {}
    # Ne persister que si on a au moins un champ significatif
    significant_fields = ["bac_type", "interests", "career_goal", "diplome_souhaite", "niveau", "cours"]
    if not any(profile.get(f) for f in significant_fields):
        return {}
    
    # Préparer les arguments pour l'outil update_profile
    args = {}
    mapping = {
        "bac_type": "dernierDiplomeObtenu",
        "interests": "interets",
        "career_goal": "objectif_professionnel",
        "diplome_souhaite": "diplomeSouhaite",
        "niveau": "niveau",
        "cours": "cours",
        "specialites": "specialites",
        "matieres_preferees": "matieres_preferees",
        "source_connaissance": "sourceConnaissanceUniversite",
        "contraintes": "contraintes",
    }
    for src_key, dst_key in mapping.items():
        val = profile.get(src_key)
        if val is not None and val != [] and val != "":
            args[dst_key] = val
    
    if not args:
        return {}
    
    try:
        result = await call_core_tool("update_profile", args, actor)
        if result.get("ok"):
            logger.info("Profil candidat persisté pour user_id=%s", actor.get("user_id"))
            return {"memory": {**(state.get("memory") or {}), "profile_persisted": True}}
        else:
            logger.warning("Échec persistance profil: %s", result.get("error"))
    except Exception as exc:
        logger.warning("Erreur appel update_profile: %s", exc)
    
    return {}


async def intent_router_node(state: AgentState) -> dict[str, Any]:
    """Route l'intention principale et décide du prochain nœud."""
    intent, conf = _classify_intent(_last_user_message(state), state.get("candidate_profile") or {})
    # Si l'utilisateur répond à une interruption humaine
    approval = state.get("human_approval") or {}
    if approval.get("required") and approval.get("approved") is None:
        # On reste en attente humaine ; le frontend/core doit fournir approved.
        return {"intent": intent, "intent_confidence": conf, "next_step": "await_human_approval"}
    mapping = {
        "greeting": "direct_dialogue",
        "info_programme": "rag_retrieve",
        "orientation": "orientation",
        "preregistration": "preregistration",
        "qcm": "qcm",
        "assignment": "assignment",
        "appointment": "appointment",
        "escalate_human": "escalate_human",
        "unknown": "direct_dialogue",
    }
    return {"intent": intent, "intent_confidence": conf, "next_step": mapping.get(intent, "direct_dialogue")}


async def rag_retrieve_node(state: AgentState) -> dict[str, Any]:
    """Récupère le contexte documentaire via rag-service (source de vérité)."""
    query = state.get("normalized_message") or _last_user_message(state)
    try:
        data = await rag_client.query(
            query=query,
            language=state.get("detected_language", "fr"),
            top_k=6,
            explain=False,
            conversation_id=state.get("conversation_id"),
        )
        raw_sources = data.get("sources") or []
        sources = [dict(src) for src in raw_sources if isinstance(src, dict)]
        # `answer` est un texte généré, PAS une preuve. L'ancien repli
        # (`... or answer`) le faisait passer pour du contexte sourcé quand
        # sources[] était vide : il est supprimé. Sans citation résolvable,
        # l'état est explicitement RAG_UNSOURCEABLE / grounded=False.
        ctx_parts = []
        for i, src in enumerate(sources[:6], start=1):
            title = src.get("title") or src.get("document_id") or f"source-{i}"
            snippet = src.get("snippet") or src.get("content") or ""
            ctx_parts.append(f"[Source {i}: {title}] {snippet}")
        rag_context = "\n".join(part for part in ctx_parts if part.strip())
        rag_route = str(data.get("route") or "")
        unsourceable = not sources or not rag_context
        grounded = bool(data.get("grounded", False)) and not unsourceable
        errors = list(state.get("errors") or [])
        if unsourceable:
            rag_route = "RAG_UNSOURCEABLE"
            rag_context = ""
            errors.append({
                "code": "RAG_UNSOURCEABLE",
                "message": (
                    "Le RAG n'a fourni aucune citation résolvable ; aucune affirmation "
                    "factuelle n'est présentée comme sourcée."
                ),
            })
        # NOTE : les routes conversationnelles (salutations) peuvent rester
        # grounded=True sans sources car elles n'énoncent aucun fait officiel.
        # Ici la route est factuelle : grounded=True exige au moins une source.
        return {
            "rag_context": rag_context,
            "sources": sources,
            "rag_route": rag_route,
            "grounded": grounded,
            "errors": errors,
            "memory": {**(state.get("memory") or {}), "last_rag_raw": {k: data.get(k) for k in ["route", "grounded", "latency_ms"]}},
        }
    except RagServiceError as exc:
        logger.warning("RAG retrieve failed: %s", exc)
        return {
            "rag_context": "",
            "sources": [],
            "rag_route": "RAG_UNAVAILABLE",
            "grounded": False,
            "errors": (state.get("errors") or []) + [{"code": "RAG_UNAVAILABLE", "message": str(exc)}],
        }


async def direct_dialogue_node(state: AgentState) -> dict[str, Any]:
    """Dialogue direct (salutations/petit guidage) sans inventer de faits."""
    lang = state.get("detected_language", "fr")
    if lang == "tn":
        msg = "3aslema! Ena SmartCampus AI. Nnajjem n3awnek fi formations IIT/ISB, orientation, préinscription, QCM w rendez-vous. Chnowa t7eb ta3ref?"
    elif lang == "arabizi":
        msg = "3aslema! Ana SmartCampus AI. Nnajjem n3awnek f formations IIT/ISB, orientation, preinscription, QCM w RDV. Chnowa t7eb ta3ref?"
    else:
        msg = "Bonjour ! Je suis SmartCampus AI. Je peux vous aider sur les formations IIT/ISB, l'orientation, la préinscription, les QCM et les rendez-vous. Que souhaitez-vous savoir ?"
    return {"final_response": msg, "grounded": True, "next_step": "self_check"}


async def orientation_node(state: AgentState) -> dict[str, Any]:
    """Prépare une orientation basée sur le profil + contexte RAG."""
    profile = state.get("candidate_profile") or {}
    rag_context = state.get("rag_context") or ""
    sources = state.get("sources") or []
    if not rag_context:
        # Pas de contexte sourcé -> pas de recommandation inventée.
        return {
            "recommendations": [],
            "final_response": (
                "Je ne dispose pas encore de contexte documentaire sourcé suffisant pour recommander une formation officielle. "
                "Précisez votre bac, vos intérêts et votre objectif, puis je lancerai une recherche RAG sourcée."
            ),
            "grounded": False,
            "next_step": "self_check",
        }
    # Recommandation prudente basée sur intérêts + sources disponibles, sans chiffres inventés.
    interests = [str(x).lower() for x in (profile.get("interests") or [])]
    recs: list[dict[str, Any]] = []
    source_titles = [s.get("title") for s in sources if s.get("title")]
    if any("informatique" in i or "ingenierie" in i for i in interests):
        recs.append({
            "formation": "Formation IIT/ISB liée à l'informatique (à confirmer selon catalogue sourcé)",
            "etablissement": "IIT/ISB",
            "score": 0.7,
            "justification": "Intérêt détecté pour l'informatique/ingénierie. Vérifier les programmes exacts dans les sources RAG.",
            "sources": source_titles[:3],
            "needs_human_validation": True,
        })
    if any("gestion" in i or "business" in i for i in interests):
        recs.append({
            "formation": "Formation IIT/ISB liée à la gestion/business (à confirmer selon catalogue sourcé)",
            "etablissement": "IIT/ISB",
            "score": 0.65,
            "justification": "Intérêt détecté pour la gestion/business. Vérifier les programmes exacts dans les sources RAG.",
            "sources": source_titles[:3],
            "needs_human_validation": True,
        })
    if not recs:
        recs.append({
            "formation": "Orientation à préciser",
            "etablissement": "IIT/ISB",
            "score": 0.4,
            "justification": "Profil incomplet. Des informations supplémentaires sont nécessaires avant recommandation officielle.",
            "sources": source_titles[:3],
            "needs_human_validation": True,
        })
    approval = _needs_human_approval("orientation", {**state, "recommendations": recs})
    return {
        "recommendations": recs,
        "human_approval": approval or {"required": False},
        "next_step": "response_generator",
    }


def _entier_profil(profil: Any, cles: tuple[str, ...]) -> Optional[int]:
    """Lit un identifiant réel du profil sans jamais en inventer un."""
    if not isinstance(profil, dict):
        return None
    for cle in cles:
        valeur = profil.get(cle)
        if valeur is None or valeur == "":
            continue
        try:
            return int(valeur)
        except (TypeError, ValueError):
            logger.warning("Identifiant de profil invalide pour %s", cle)
    return None


async def preregistration_node(state: AgentState) -> dict[str, Any]:
    """Prépare une préinscription via core-backend tool, avec HITL obligatoire."""
    approval = state.get("human_approval") or {}
    if not approval.get("approved"):
        return {
            "human_approval": _needs_human_approval("preregistration", state) or {"required": True, "action": "confirm_preregistration"},
            "next_step": "response_generator",
        }
    actor = state.get("actor") or {"role": "V"}
    profil = state.get("candidate_profile") or {}
    args: dict[str, Any] = {
        "candidate_profile": profil,
        "conversation_id": state.get("conversation_id"),
        "source": "ai-agent-service",
        # Consentement explicite confirmé par le HITL ci-dessus (jamais avant).
        "consentement": True,
        "consent_version": "2026-01",
    }
    formation_id = _entier_profil(profil, ("formation_id", "formationId", "id_formation"))
    if formation_id is not None:
        args["formation_id"] = formation_id
    result = await call_core_tool("create_preregistration", args, actor)
    return {
        "preregistration": result.get("result") or {},
        "tool_calls": (state.get("tool_calls") or []) + [{"tool": "create_preregistration", "ok": result.get("ok", False)}],
        "errors": (state.get("errors") or []) + ([] if result.get("ok") else [{"code": "CORE_TOOL_ERROR", "message": str(result.get("error"))}]),
        "next_step": "response_generator",
    }


def _preinscription_id_depuis_etat(state: AgentState) -> Optional[int]:
    """Récupère l'identifiant réel de préinscription produit par l'outil core."""
    preinscription = state.get("preregistration")
    memoire = state.get("memory")
    candidats = [
        state.get("preinscription_id"),
        preinscription.get("id") if isinstance(preinscription, dict) else None,
        preinscription.get("preinscription_id") if isinstance(preinscription, dict) else None,
        memoire.get("preinscription_id") if isinstance(memoire, dict) else None,
        memoire.get("preregistration_id") if isinstance(memoire, dict) else None,
    ]
    for candidat in candidats:
        if candidat is None or candidat == "":
            continue
        try:
            return int(candidat)
        except (TypeError, ValueError):
            logger.warning("Identifiant de préinscription invalide dans l'état agent")
    return None


async def qcm_node(state: AgentState) -> dict[str, Any]:
    """Génère/récupère le QCM via le core-backend uniquement, sans fallback inventé."""
    actor = state.get("actor") or {"role": "V"}
    preinscription_id = _preinscription_id_depuis_etat(state)
    profil = state.get("candidate_profile") or {}
    args: dict[str, Any] = {}
    if preinscription_id is not None:
        args["preinscription_id"] = preinscription_id
    candidat_id = _entier_profil(profil, ("candidate_id", "candidat_id"))
    if candidat_id is not None:
        args["candidate_id"] = candidat_id

    result = await call_core_tool("generate_qcm", args, actor)
    ok = bool(result.get("ok"))
    qcm_state = (result.get("result") or {}) if ok else {}
    erreurs = list(state.get("errors") or [])
    if not ok:
        erreur = result.get("error") or {}
        code = erreur.get("code") or "CORE_TOOL_ERROR"
        message = erreur.get("message") or (
            "Aucun QCM officiel disponible (préinscription introuvable ou service indisponible)."
        )
        erreurs.append({"code": code, "message": str(message)})

    return {
        "qcm_state": qcm_state,
        "tool_calls": (state.get("tool_calls") or []) + [{"tool": "generate_qcm", "ok": ok}],
        "errors": erreurs,
        "next_step": "response_generator",
    }


async def assignment_node(state: AgentState) -> dict[str, Any]:
    """Demande d'affectation enseignant via core-backend (Rôle R/E selon politique core)."""
    actor = state.get("actor") or {"role": "V"}
    result = await call_core_tool("assign_teacher", {"candidate_profile": state.get("candidate_profile") or {}}, actor)
    return {
        "memory": {**(state.get("memory") or {}), "assignment": result.get("result")},
        "tool_calls": (state.get("tool_calls") or []) + [{"tool": "assign_teacher", "ok": result.get("ok", False)}],
        "errors": (state.get("errors") or []) + ([] if result.get("ok") else [{"code": "CORE_TOOL_ERROR", "message": str(result.get("error"))}]),
        "next_step": "response_generator",
    }


async def appointment_node(state: AgentState) -> dict[str, Any]:
    """Planification/issue de rendez-vous via core-backend, HITL si confirmation officielle."""
    approval = state.get("human_approval") or {}
    needs = _needs_human_approval("appointment", state)
    if needs and not approval.get("approved"):
        return {"human_approval": needs, "next_step": "response_generator"}
    actor = state.get("actor") or {"role": "V"}
    args = {
        "candidate_profile": state.get("candidate_profile") or {},
        "request": _last_user_message(state),
        # Le core refuse toute création sans cette confirmation explicite.
        "confirmed": bool(approval.get("approved")),
    }
    result = await call_core_tool("schedule_appointment", args, actor)
    return {
        "appointment": result.get("result") or {},
        "tool_calls": (state.get("tool_calls") or []) + [{"tool": "schedule_appointment", "ok": result.get("ok", False)}],
        "errors": (state.get("errors") or []) + ([] if result.get("ok") else [{"code": "CORE_TOOL_ERROR", "message": str(result.get("error"))}]),
        "next_step": "response_generator",
    }


async def escalate_human_node(state: AgentState) -> dict[str, Any]:
    """Escalade vers un humain/responsable via core-backend."""
    actor = state.get("actor") or {"role": "V"}
    args = {"reason": _last_user_message(state), "conversation_id": state.get("conversation_id")}
    result = await call_core_tool("escalate", args, actor)
    msg = "Votre demande a été transmise pour prise en charge humaine." if result.get("ok") else "Je n'ai pas pu créer l'escalade automatiquement. Veuillez contacter l'administration IIT/ISB."
    return {
        "escalation": result.get("result") or {},
        "final_response": msg,
        "tool_calls": (state.get("tool_calls") or []) + [{"tool": "escalate", "ok": result.get("ok", False)}],
        "next_step": "self_check",
    }


async def response_generator_node(state: AgentState) -> dict[str, Any]:
    """Génère la réponse finale en respectant le grounding RAG."""
    if state.get("final_response"):
        return {"next_step": "self_check"}

    lang = state.get("detected_language", "fr")
    intent = state.get("intent", "unknown")
    approval = state.get("human_approval") or {}
    if approval.get("required") and not approval.get("approved"):
        action = approval.get("action", "action_officielle")
        reason = approval.get("reason", "Validation humaine requise.")
        return {
            "final_response": (
                f"Validation humaine requise avant de continuer ({action}). {reason} "
                "Répondez avec une approbation explicite pour exécuter cette action officielle."
            ),
            "grounded": True,
            "next_step": "self_check",
        }

    # Génération par le LLM local (qwen2.5:7b) pour les questions documentaires.
    # Le contexte RAG est injecté dans le prompt ; un chiffre absent du contexte
    # fait rejeter la réponse au profit du fallback déterministe ci-dessous.
    if intent in {"info_programme", "orientation"} and state.get("rag_context"):
        llm_reponse = await _llm_grounded_answer(state)
        if llm_reponse:
            return {
                "final_response": _ajouter_sources(llm_reponse, list(state.get("sources") or [])),
                "grounded": True,
                "next_step": "self_check",
            }

    # Réponses basées sur résultats d'outils / état
    if intent == "preregistration" and state.get("preregistration"):
        return {"final_response": "Votre demande de préinscription a été traitée via le système officiel. Un responsable peut la valider si nécessaire.", "grounded": True, "next_step": "self_check"}
    if intent == "qcm":
        qcm = state.get("qcm_state") or {}
        questions = qcm.get("questions") if isinstance(qcm, dict) else None
        qcm_id = qcm.get("id") if isinstance(qcm, dict) else None
        if qcm_id is not None or questions:
            identifiant = f" (n°{qcm_id})" if qcm_id is not None else ""
            return {
                "final_response": f"Votre QCM officiel{identifiant} est disponible dans le système. Je peux vous guider pour y répondre.",
                "grounded": True,
                "next_step": "self_check",
            }
        return {
            "final_response": (
                "Je n'ai pas pu obtenir de QCM officiel : aucune donnée réelle disponible ou service momentanément indisponible. "
                "Je ne présente pas de QCM inventé. Réessayez après la préinscription ou contactez le responsable."
            ),
            "grounded": False,
            "next_step": "self_check",
        }
    if intent == "appointment" and state.get("appointment"):
        return {"final_response": "La demande de rendez-vous a été transmise au système officiel. Je ne confirme pas d'horaire définitif sans validation humaine.", "grounded": True, "next_step": "self_check"}
    if intent == "assignment":
        if any(e.get("code") == "CORE_TOOL_ERROR" for e in (state.get("errors") or [])):
            return {"final_response": "Je ne peux pas effectuer l'affectation automatiquement pour le moment. Un responsable doit vérifier la demande.", "grounded": True, "next_step": "self_check"}
        return {"final_response": "La demande d'affectation a été transmise au système officiel.", "grounded": True, "next_step": "self_check"}

    # Réponse RAG/orientation grounded
    context = state.get("rag_context") or ""
    sources = state.get("sources") or []
    profile = state.get("candidate_profile") or {}
    question = _last_user_message(state)
    if not context and intent in {"info_programme", "orientation"}:
        return {
            "final_response": (
                "Je ne trouve pas de contexte documentaire sourcé suffisant pour répondre avec certitude. "
                "Je ne peux pas inventer de faits officiels. Pouvez-vous préciser la formation/campus (IIT ou ISB) ?"
            ),
            "grounded": False,
            "next_step": "self_check",
        }

    # Génération déterministe grounded (pas d'appel LLM obligatoire en tests/offline)
    lines = []
    if intent == "orientation" and state.get("recommendations"):
        lines.append("Recommandations préliminaires (à valider humainement) :")
        for i, rec in enumerate(state.get("recommendations") or [], start=1):
            lines.append(f"{i}. {rec.get('formation')} - {rec.get('justification')}")
    else:
        lines.append("Réponse basée sur les documents officiels disponibles :")
        # Résumé prudent du contexte récupéré
        snippet = context[:700].strip()
        lines.append(snippet if snippet else "Contexte RAG récupéré mais vide.")
    if sources:
        src_labels = []
        for s in sources[:3]:
            title = s.get("title") or s.get("document_id") or "Source"
            src_labels.append(f"[Source: {title}]")
        lines.append("Sources: " + " ".join(src_labels))
    if profile.get("missing_fields"):
        lines.append("Pour affiner la réponse, il me manque: " + ", ".join(profile["missing_fields"]) + ".")
    # Adaptation langue légère
    if lang == "tn":
        lines.insert(0, "Houni el jawab 3la asas el sources el rasmiya el mawjouda:")
    elif lang == "arabizi":
        lines.insert(0, "Houni jawab mabni 3la sources rasmiya mawjouda:")
    return {"final_response": "\n".join(lines).strip(), "grounded": bool(context), "next_step": "self_check"}


async def self_check_node(state: AgentState) -> dict[str, Any]:
    """Vérification finale: pas d'invention, mention incertitude si non sourcé."""
    response = (state.get("final_response") or "").strip()
    context = (state.get("rag_context") or "").strip()
    intent = state.get("intent")
    unsafe_claim_patterns = [r"\b\d+\s*(dt|dinar|dinars)\b", r"\bdate\s+limite\b"]
    # Si réponse info/orientation sans contexte, ajouter garde-fou.
    if intent in {"info_programme", "orientation"} and not context:
        if "ne peux pas inventer" not in response.lower() and "ma3andiich" not in response.lower():
            response = (
                "Je ne dispose pas de contexte documentaire sourcé suffisant pour confirmer cette information officielle. "
                + response
            ).strip()
        return {"final_response": response, "grounded": False, "next_step": "end"}
    # Si contexte absent mais réponse contient chiffres potentiellement sensibles, on garde prudence.
    if not context and any(re.search(p, response.lower()) for p in unsafe_claim_patterns):
        response = "Je ne peux pas confirmer des chiffres officiels sans source documentaire vérifiée."
        return {"final_response": response, "grounded": False, "next_step": "end"}
    return {"final_response": response, "next_step": "end"}
