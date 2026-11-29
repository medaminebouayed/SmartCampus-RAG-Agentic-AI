"""
Contexte de requête partagé (request-id) basé sur `contextvars`.

Le format d'erreur imposé par `docs/CONTRACTS.md` section 7 contient
obligatoirement un `request_id`. Le middleware HTTP le place dans un
`ContextVar` : les couches profondes (pipeline RAG, clients Ollama, graphe,
SQL) peuvent ainsi l'inclure dans leurs journaux sans recevoir l'objet
`Request` de FastAPI.
"""

from __future__ import annotations

from contextvars import ContextVar

# Valeur par défaut utilisée uniquement lors d'appels directs (scripts, tests)
# en dehors d'une requête HTTP.
_request_id: ContextVar[str] = ContextVar("rag_request_id", default="-")


def set_request_id(value: str) -> object:
    """Installe l'identifiant de requête et retourne le jeton de restauration."""
    return _request_id.set(value)


def reset_request_id(token: object) -> None:
    """Restaure l'identifiant précédent (appelé en fin de requête)."""
    _request_id.reset(token)  # type: ignore[arg-type]


def get_request_id() -> str:
    """Retourne l'identifiant de la requête en cours (`req_<uuid>` en HTTP)."""
    return _request_id.get()
