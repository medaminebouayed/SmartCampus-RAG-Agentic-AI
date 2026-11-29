"""Dépendances d'authentification, d'autorisation et de périmètre.

Les quatre acteurs sont V / C / E / R. Le Responsable (R) dispose d'un
périmètre global IIT + ISB : il peut donc accéder à toutes les routes.
Un enseignant ne peut atteindre un dossier que s'il lui est affecté
(``CANDIDATE_003``, vérifié dans les endpoints concernés — Table 33).

Deux mécanismes se complètent :

* la liste explicite des rôles autorisés par route (``require_roles``) ;
* la matrice Casbin (``rbac_model.conf`` / ``rbac_policy.csv``) vérifiée
  à chaque requête.

Les visiteurs sont identifiés par le cookie ``visitor_session`` ou
l'en-tête ``X-Session-Token`` ; les utilisateurs par le cookie httpOnly
``access_token`` ou le header ``Authorization: Bearer``.
"""

import secrets
from typing import Optional

from fastapi import Depends, Header, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.casbin_enforcer import check_permission
from app.core.config import settings
from app.core.exceptions import (
    AccessForbiddenException,
    RGPDUnavailableException,
    UnauthorizedException,
)
from app.core.security import decode_token
from app.db.base import get_db
from app.db.models import Utilisateur, Visiteur

bearer_scheme = HTTPBearer(auto_error=False)


class AuthenticatedEntity:
    """Identité résolue pour la requête courante (utilisateur ou visiteur)."""

    def __init__(
        self,
        user_id: Optional[int] = None,
        role: str = "V",
        is_visitor: bool = True,
        session_token: Optional[str] = None,
        visitor_id: Optional[int] = None,
        email: Optional[str] = None,
        user: Optional[Utilisateur] = None,
    ) -> None:
        self.user_id = user_id
        self.role = role
        self.is_visitor = is_visitor
        self.session_token = session_token
        self.visitor_id = visitor_id
        self.email = email
        self.user = user

    def __repr__(self) -> str:  # pragma: no cover - purement diagnostique
        return f"<Identité role={self.role} user_id={self.user_id} session={self.session_token}>"


async def get_current_entity(
    request: Request,
    auth: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_session_token: Optional[str] = Header(None, alias="X-Session-Token"),
    db: AsyncSession = Depends(get_db),
) -> AuthenticatedEntity:
    """Résout l'appelant depuis un JWT ou un jeton de session visiteur."""
    jeton: Optional[str] = None
    if auth and auth.credentials:
        jeton = auth.credentials
    elif request.cookies.get("access_token"):
        jeton = request.cookies.get("access_token")

    if jeton:
        payload = decode_token(jeton, types=("access",))
        sub = payload.get("sub")
        try:
            identifiant = int(sub)
        except (TypeError, ValueError) as exc:
            raise UnauthorizedException("AUTH_002 : identifiant de jeton invalide") from exc
        utilisateur = (
            await db.execute(select(Utilisateur).where(Utilisateur.id == identifiant))
        ).scalar_one_or_none()
        if utilisateur is None or not utilisateur.is_active:
            raise UnauthorizedException("Utilisateur inactif ou supprimé")
        if utilisateur.date_effacement is not None:
            raise RGPDUnavailableException()
        return AuthenticatedEntity(
            user_id=utilisateur.id,
            role=utilisateur.role.value,
            is_visitor=False,
            email=utilisateur.email,
            user=utilisateur,
        )

    jeton_visiteur = (
        request.cookies.get("visitor_session")
        or x_session_token
        or request.query_params.get("session_token")
    )
    if jeton_visiteur:
        try:
            payload = decode_token(jeton_visiteur, types=("visitor",))
            session_token = str(payload.get("sub"))
        except Exception:
            # Un jeton brut peut être transmis par un client legacy : on le
            # conserve tel quel, il ne donnera accès qu'aux données de cette session.
            session_token = jeton_visiteur
        visiteur = (
            await db.execute(select(Visiteur).where(Visiteur.sessionToken == session_token))
        ).scalar_one_or_none()
        return AuthenticatedEntity(
            role="V",
            is_visitor=True,
            session_token=session_token,
            visitor_id=visiteur.id if visiteur else None,
            email=visiteur.email_verifie if visiteur else None,
        )

    # Identité anonyme : les routes publiques créent une session si nécessaire.
    return AuthenticatedEntity(role="V", is_visitor=True)


def require_roles(*roles: str):
    """Fabrique une dépendance qui impose un rôle et la matrice Casbin."""

    async def verifier(
        request: Request,
        entity: AuthenticatedEntity = Depends(get_current_entity),
    ) -> AuthenticatedEntity:
        # Le Responsable (R) a une portée globale sur IIT et ISB.
        if entity.role != "R" and entity.role not in roles:
            if entity.is_visitor:
                raise UnauthorizedException(
                    "AUTH_001 : authentification requise pour cette ressource"
                )
            raise AccessForbiddenException(
                f"AUTH_003 : accès interdit pour le rôle {entity.role}"
            )
        # Deuxième barrière : politique Casbin, appliquée à chaque requête.
        if not check_permission(entity.role, request.url.path, request.method):
            raise AccessForbiddenException(
                f"AUTH_003 : {entity.role} n'est pas autorisé sur {request.url.path}"
            )
        return entity

    return verifier


async def get_optional_entity(
    entity: AuthenticatedEntity = Depends(get_current_entity),
) -> AuthenticatedEntity:
    """Alias explicite pour les routes publiques qui acceptent V et C."""
    return entity


async def require_internal_token(
    x_internal_token: Optional[str] = Header(None, alias="X-Internal-Token"),
) -> str:
    """Vérifie le jeton partagé des appels inter-services (CONTRACTS.md §0).

    Les routes ``/internal/*`` sont en outre isolées sur le réseau
    ``backend_internal_net`` ; ce jeton est la seconde barrière.
    """
    attendu = settings.INTERNAL_SERVICE_TOKEN
    if not x_internal_token or not secrets.compare_digest(x_internal_token, attendu):
        raise UnauthorizedException("AUTH_001 : jeton inter-services invalide")
    return x_internal_token
