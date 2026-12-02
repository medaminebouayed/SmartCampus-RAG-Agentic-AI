"""Regroupement des routeurs publics et internes de l'API v1.

Les rôles exposés sont V / C / E / R ; le router ``internal`` est protégé par
``X-Internal-Token`` et n'est pas accessible depuis le réseau public.
"""

from fastapi import APIRouter

from app.api.v1 import (
    admin,
    appointments,
    auth,
    candidates,
    conversations,
    documents,
    emails,
    formations,
    formations_admin,
    internal,
    notifications,
    preinscriptions,
    qcm,
    recommendations,
    stats,
)

api_router = APIRouter()

api_router.include_router(internal.router)
api_router.include_router(auth.router)
api_router.include_router(formations.router)
api_router.include_router(formations_admin.router)
api_router.include_router(preinscriptions.router)
api_router.include_router(candidates.router)
api_router.include_router(conversations.router)
api_router.include_router(documents.router)
api_router.include_router(recommendations.router)
api_router.include_router(qcm.router)
api_router.include_router(appointments.router)
api_router.include_router(notifications.router)
api_router.include_router(emails.router)
api_router.include_router(stats.router)
api_router.include_router(admin.router)
