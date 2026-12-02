import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timezone

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.db.base import get_db
from app.db.models import Utilisateur, Visiteur, RoleEnum
from app.schemas.auth import (
    LoginRequest, LoginResponse, TokenRefreshRequest, VisitorSessionResponse,
    OTPRequest, OTPVerify
)
from app.core.security import (
    verify_password, create_access_token, create_refresh_token,
    create_visitor_session_token, decode_token
)
from app.core.exceptions import (
    InvalidCredentialsException, UnauthorizedException, SmartCampusException,
    ServiceUnavailableException,
)
from app.core.http_client import post_json
from app.core.config import settings
from app.api.deps import get_current_entity, AuthenticatedEntity

router = APIRouter(prefix="/auth", tags=["Authentification & Comptes"])

OTP_TTL_SECONDS = 10 * 60
OTP_MAX_ATTEMPTS = 5
OTP_MAX_REQUESTS_PER_HOUR = 3


def _otp_key(email: str) -> str:
    """Clé Redis dérivée de l'email (jamais l'email en clair dans les logs)."""
    empreinte = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()
    return f"otp:{empreinte}"


def _otp_digest(email: str, code: str) -> str:
    """Code stocké sous forme de HMAC : jamais de code en clair dans Redis."""
    message = f"{email.strip().lower()}:{code}".encode("utf-8")
    return hmac.new(
        settings.INTERNAL_SERVICE_TOKEN.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


async def _otp_redis():
    """Connexion Redis à la demande (aucune au moment de l'import)."""
    try:
        return aioredis.from_url(settings.redis_url, decode_responses=True)
    except Exception as exc:  # pragma: no cover - configuration invalide
        raise ServiceUnavailableException("Stockage OTP indisponible", "AUTH_005") from exc


def _set_cookie(
    response: Response, key: str, value: str, max_age: int
) -> None:
    """Cookie httpOnly conforme à la configuration (Secure/SameSite/Domaine)."""
    response.set_cookie(
        key=key,
        value=value,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.COOKIE_SAMESITE,
        domain=settings.COOKIE_DOMAIN,
        max_age=max_age,
        path="/",
    )


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    _set_cookie(response, "access_token", access_token, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    _set_cookie(response, "refresh_token", refresh_token, settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400)


def _utilisateur_dto(user: Utilisateur) -> dict:
    """Profil minimal attendu par le frontend (`UtilisateurAuthentifie`)."""
    return {
        "id": user.id,
        "role": user.role.value if hasattr(user.role, "value") else str(user.role),
        "nom": user.nom,
        "prenom": user.prenom,
        "email": user.email,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }

@router.post("/visitor", response_model=VisitorSessionResponse, summary="Générer un jeton de session visiteur")
async def create_visitor_session(response: Response, db: AsyncSession = Depends(get_db)):
    """Creates a 30-day sliding session for anonymous visitors (V)."""
    session_id = f"sess_{uuid.uuid4()}"
    token = create_visitor_session_token(session_id)
    
    # La BNE stocke l'identifiant court (`sess_uuid`), pas le JWT signé :
    # `sessionToken` est VARCHAR(255) et un JWT dépasse cette limite. Le client
    # reçoit le JWT ; `get_current_entity` le décode puis cherche ce `sub` en DB.
    visiteur = Visiteur(sessionToken=session_id)
    db.add(visiteur)
    await db.commit()

    # Cookie httpOnly ; Secure/SameSite pilotés par la configuration (Table 35 & 36).
    _set_cookie(response, "visitor_session", token, settings.VISITOR_SESSION_EXPIRE_DAYS * 86400)
    return VisitorSessionResponse(session_token=token)

@router.post("/login", response_model=LoginResponse, summary="Connexion candidat, enseignant ou responsable")
async def login(req: LoginRequest, response: Response, db: AsyncSession = Depends(get_db)):
    """Authentifie les utilisateurs C / E / R et fournit access + refresh JWT."""
    stmt = select(Utilisateur).where(Utilisateur.email == req.email)
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()

    if not user or not user.is_active or not verify_password(req.password, user.motDePasse):
        raise InvalidCredentialsException("Email ou mot de passe incorrect")

    access_token = create_access_token(subject=str(user.id), role=user.role.value)
    refresh_token = create_refresh_token(subject=str(user.id), role=user.role.value)

    # Stockage httpOnly ; Secure/SameSite pilotés par la configuration.
    _set_auth_cookies(response, access_token, refresh_token)

    return LoginResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user_id=user.id,
        nom=user.nom,
        prenom=user.prenom,
        email=user.email,
        role=user.role
    )

@router.post("/refresh", summary="Renouveler le jeton d'accès")
async def refresh_token(req: TokenRefreshRequest, db: AsyncSession = Depends(get_db)):
    """Refreshes a 15-minute access token using a valid refresh token."""
    payload = decode_token(req.refresh_token)
    if payload.get("type") != "refresh":
        raise UnauthorizedException("Type de jeton invalide")

    user_id = payload.get("sub")
    stmt = select(Utilisateur).where(Utilisateur.id == int(user_id))
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()
    if not user:
        raise UnauthorizedException("Utilisateur non trouvé")

    new_access_token = create_access_token(subject=str(user.id), role=user.role.value)
    return {"access_token": new_access_token, "token_type": "Bearer"}


@router.post("/logout", summary="Fermer la session locale (suppression des cookies httpOnly)")
async def logout(request: Request, response: Response):
    """Supprime réellement les cookies de session côté client.

    Les jetons JWT sont stateless : la révocation serveur n'existe pas dans
    cette version. La suppression des cookies empêche toute réutilisation par
    le navigateur ; un jeton volé reste valable jusqu'à son expiration courte
    (15 min pour l'access, rotation à implémenter côté refresh).
    """
    noms = ("access_token", "refresh_token", "visitor_session")
    for nom in noms:
        response.delete_cookie(
            key=nom,
            path="/",
            secure=settings.cookie_secure,
            samesite=settings.COOKIE_SAMESITE,
            domain=settings.COOKIE_DOMAIN,
        )
    return {
        "status": "success",
        "message": "Session fermée",
        "cookies_cleares": [nom for nom in noms if nom in request.cookies],
    }

@router.post("/otp/request", summary="Demande de code OTP")
async def request_otp(req: OTPRequest):
    """Génère un OTP aléatoire, le stocke en Redis (HMAC) et l'envoie par email."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    key = _otp_key(str(req.email))
    quota_key = f"{key}:quota"
    attempts_key = f"{key}:attempts"
    redis_client = await _otp_redis()

    try:
        pipeline = redis_client.pipeline()
        await pipeline.incr(quota_key)
        await pipeline.expire(quota_key, 3600, nx=True)
        quota = (await pipeline.execute())[0]
        if quota > OTP_MAX_REQUESTS_PER_HOUR:
            raise SmartCampusException(429, "AUTH_005", "Trop de demandes OTP, réessayez plus tard")

        pipeline = redis_client.pipeline()
        await pipeline.set(key, _otp_digest(str(req.email), code), ex=OTP_TTL_SECONDS)
        await pipeline.delete(attempts_key)
        await pipeline.execute()
    except SmartCampusException:
        raise
    except Exception as exc:
        raise ServiceUnavailableException("Stockage OTP indisponible", "AUTH_005") from exc
    finally:
        await redis_client.aclose()

    try:
        resultat = await post_json(
            f"{settings.NOTIFICATION_SERVICE_URL}/internal/email",
            {
                "to": str(req.email),
                "template": "otp",
                "context": {
                    "code": code,
                    "expire_minutes": OTP_TTL_SECONDS // 60,
                    "prenom": "",
                },
                "language": req.language,
                "idempotency_key": f"otp-{uuid.uuid4().hex}",
            },
            timeout=20.0,
            code_erreur="SERVICE_UNAVAILABLE",
        )
        if resultat.get("_mock") or resultat.get("status") in {"failed", "error"}:
            raise ServiceUnavailableException("Service OTP indisponible", "AUTH_005")
    except Exception:
        # Le code n'a jamais été délivré : on le retire pour éviter un OTP orphelin.
        try:
            nettoyage = await _otp_redis()
            await nettoyage.delete(key, attempts_key)
            await nettoyage.aclose()
        except Exception:
            pass
        raise

    return {
        "status": "success",
        "message": f"Code OTP envoyé avec succès à {req.email}",
        "expires_in": OTP_TTL_SECONDS,
    }


@router.post("/otp/verify", summary="Vérification du code OTP")
async def verify_otp(
    req: OTPVerify,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Vérifie le code réel envoyé par email et ouvre la session C/E/R."""
    key = _otp_key(str(req.email))
    attempts_key = f"{key}:attempts"
    redis_client = await _otp_redis()

    try:
        attendu = await redis_client.get(key)
        if not attendu:
            raise SmartCampusException(400, "AUTH_005", "Code OTP incorrect ou expiré")

        fourni = _otp_digest(str(req.email), req.otp_code)
        if not hmac.compare_digest(str(attendu), fourni):
            tentatives = await redis_client.incr(attempts_key)
            await redis_client.expire(attempts_key, OTP_TTL_SECONDS, nx=True)
            if tentatives >= OTP_MAX_ATTEMPTS:
                await redis_client.delete(key, attempts_key)
            raise SmartCampusException(400, "AUTH_005", "Code OTP incorrect ou expiré")

        # Succès : consommation immédiate (rejeu impossible).
        await redis_client.delete(key, attempts_key)
    except SmartCampusException:
        raise
    except Exception as exc:
        raise ServiceUnavailableException("Stockage OTP indisponible", "AUTH_005") from exc
    finally:
        await redis_client.aclose()

    email = str(req.email).strip().lower()
    resultat = await db.execute(select(Utilisateur).where(Utilisateur.email == email))
    user = resultat.scalar_one_or_none()
    if not user or not user.is_active:
        raise SmartCampusException(404, "AUTH_006", "Compte utilisateur introuvable ou désactivé")

    access_token = create_access_token(subject=str(user.id), role=user.role.value)
    refresh_token = create_refresh_token(subject=str(user.id), role=user.role.value)
    _set_auth_cookies(response, access_token, refresh_token)

    return {
        "valide": True,
        "status": "verified",
        "email": user.email,
        "utilisateur": _utilisateur_dto(user),
    }

@router.get("/me", summary="Consulter son profil utilisateur")
async def get_me(entity: AuthenticatedEntity = Depends(get_current_entity), db: AsyncSession = Depends(get_db)):
    if entity.is_visitor:
        return {"role": "V", "session_token": entity.session_token}
    
    stmt = select(Utilisateur).where(Utilisateur.id == entity.user_id)
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()
    return {
        "id": user.id,
        "nom": user.nom,
        "prenom": user.prenom,
        "email": user.email,
        "role": user.role.value,
        "telephone": user.telephone
    }
