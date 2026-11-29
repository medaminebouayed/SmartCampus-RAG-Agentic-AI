"""Primitives de sécurité : bcrypt coût 12 et jetons JWT.

* Les mots de passe et les refresh tokens sont hachés avec bcrypt (coût 12).
* Les access tokens vivent 15 minutes, les refresh tokens 7 jours et les
  sessions visiteuses 30 jours (glissantes).
* Chaque jeton porte un ``jti`` unique afin de permettre la révocation et
  l'audit, ainsi qu'un ``type`` explicite (access / refresh / visitor).

Nous utilisons directement la bibliothèque ``bcrypt`` (et non l'adaptateur
passlib, incompatible avec bcrypt ≥ 5). Les mots de passe sont limités à
72 octets, limite physique de l'algorithme bcrypt.
"""

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import bcrypt
import jwt
from jwt.utils import base64url_encode

from app.core.config import settings
from app.core.exceptions import TokenExpiredException, UnauthorizedException

LIMITE_MOT_DE_PASSE_OCTETS = 72


class MotDePasseTropLongError(ValueError):
    """Levée lorsqu'un mot de passe dépasse la limite bcrypt de 72 octets."""


def _octets(texte: str) -> bytes:
    """Encode un secret en UTF-8 en vérifiant la limite bcrypt."""
    brut = texte.encode("utf-8")
    if len(brut) > LIMITE_MOT_DE_PASSE_OCTETS:
        raise MotDePasseTropLongError(
            "Le mot de passe ne peut pas dépasser 72 octets (limite bcrypt)"
        )
    return brut


def get_password_hash(password: str) -> str:
    """Hache un mot de passe avec bcrypt au coût configuré (12 par défaut)."""
    sel = bcrypt.gensalt(rounds=settings.BCRYPT_ROUNDS)
    return bcrypt.hashpw(_octets(password), sel).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Vérifie un mot de passe en clair contre son empreinte bcrypt."""
    try:
        return bcrypt.checkpw(_octets(plain_password), hashed_password.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def hash_token(token: str) -> str:
    """Hache un refresh token pour stockage en base (bcrypt coût 12)."""
    return get_password_hash(token)


def verify_token_hash(token: str, token_hash: str) -> bool:
    """Vérifie un refresh token contre l'empreinte stockée en base."""
    return verify_password(token, token_hash)


def _now() -> datetime:
    """Horodatage UTC courant (les payloads JWT utilisent des secondes)."""
    return datetime.now(timezone.utc)


def _encoder(payload: Dict[str, Any]) -> str:
    """Signe un payload JWT avec l'algorithme configuré."""
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_access_token(subject: str, role: str, expires_delta: Optional[timedelta] = None) -> str:
    """Crée un access token de 15 minutes pour C/E/R."""
    now = _now()
    expire = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    return _encoder({
        "sub": str(subject),
        "role": role,
        "type": "access",
        "iat": now,
        "nbf": now,
        "exp": expire,
        "jti": base64url_encode(secrets.token_bytes(16)).decode("ascii"),
    })


def create_refresh_token(subject: str, role: str) -> str:
    """Crée un refresh token de 7 jours ; sa rotation est gérée en base."""
    now = _now()
    return _encoder({
        "sub": str(subject),
        "role": role,
        "type": "refresh",
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        "jti": base64url_encode(secrets.token_bytes(16)).decode("ascii"),
    })


def create_visitor_session_token(session_id: str, renew: bool = True) -> str:
    """Crée (ou prolonge) le jeton de session visiteur glissant de 30 jours."""
    now = _now()
    return _encoder({
        "sub": str(session_id),
        "role": "V",
        "type": "visitor",
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(days=settings.VISITOR_SESSION_EXPIRE_DAYS),
        "jti": base64url_encode(secrets.token_bytes(16)).decode("ascii"),
        "sliding": bool(renew),
    })


def decode_token(token: str, types: Optional[tuple[str, ...]] = None) -> Dict[str, Any]:
    """Valide la signature et l'expiration, puis contrôle le type attendu."""
    if not token:
        raise UnauthorizedException("Jeton de sécurité absent")
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredException("AUTH_001 : le jeton a expiré") from exc
    except jwt.PyJWTError as exc:
        raise UnauthorizedException("AUTH_002 : jeton de sécurité invalide") from exc
    if types is not None and payload.get("type") not in types:
        raise UnauthorizedException("AUTH_002 : type de jeton invalide")
    return payload
