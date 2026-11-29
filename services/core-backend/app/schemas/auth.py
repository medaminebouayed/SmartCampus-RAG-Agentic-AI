"""DTOs d'authentification : sessions visiteur, OTP, login, refresh, users."""

from datetime import datetime
from typing import Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, EmailStr, Field

from app.db.models import RoleEnum


class AnonymousSessionRequest(BaseModel):
    """Corps de ``POST /auth/sessions/anonymous`` (IP prise depuis la requête)."""

    model_config = ConfigDict(extra="forbid")

    user_agent: Optional[str] = Field(None, max_length=500, description="Agent navigateur du visiteur")
    language: str = Field("fr", pattern="^[a-z]{2}$", description="Langue préférée ('fr' ou 'en')")
    consent_session: bool = Field(
        False, description="Consentement à la création d'une session de conversation"
    )


class AnonymousSessionResponse(BaseModel):
    """Réponse de création de session visiteuse (cookie httpOnly en plus)."""

    model_config = ConfigDict(from_attributes=True)

    session_id: int
    session_token: str
    role: RoleEnum = RoleEnum.V
    expires_in_days: int = 30
    created_at: datetime


class OTPRequest(BaseModel):
    """Demande d'envoi d'un code OTP à 6 chiffres."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    session_token: Optional[str] = Field(None, description="Session visiteur à lier au code")
    language: str = Field("fr", pattern="^[a-z]{2}$")


class OTPVerifyRequest(BaseModel):
    """Vérification d'un code OTP (expiration 10 min, 5 essais maximum)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    code: str = Field(..., pattern=r"^\d{6}$", description="Code à 6 chiffres reçu par email")
    session_token: Optional[str] = None


class OTPResponse(BaseModel):
    """Réponse uniforme des routes OTP."""

    message: str
    email: EmailStr
    expires_in_seconds: int = 600
    # Le code n'est renvoyé qu'en développement / tests (jamais en production).
    dev_code: Optional[str] = Field(None, exclude=True)


class LoginRequest(BaseModel):
    """Identifiants C/E/R (les visiteurs n'ont pas de mot de passe)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    # Le frontend historique envoie `motDePasse` ; les clients API envoient `password`.
    password: str = Field(
        ...,
        min_length=1,
        max_length=72,
        validation_alias=AliasChoices("password", "motDePasse"),
    )


class TokenResponse(BaseModel):
    """Réponse de login / refresh : les jetons sont aussi posés en cookies."""

    model_config = ConfigDict(from_attributes=True)

    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in: int = 900
    user_id: int
    nom: str
    prenom: str
    email: EmailStr
    role: RoleEnum


class ConvertVisitorRequest(BaseModel):
    """Conversion d'une session V vérifiée en compte C (section 6.8 DOCX)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    nom: str = Field(..., min_length=1, max_length=100)
    prenom: str = Field(..., min_length=1, max_length=100)
    password: Optional[str] = Field(None, min_length=8, max_length=72)
    consent: bool = Field(..., description="Consentement RGPD explicite (case à cocher)")


class UserCreateRequest(BaseModel):
    """Création d'un utilisateur par le Responsable (C ou E uniquement)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    nom: str = Field(..., min_length=1, max_length=100)
    prenom: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=8, max_length=72)
    role: RoleEnum = Field(..., description="C (candidat) ou E (enseignant), ou R (responsable)")
    telephone: Optional[str] = Field(None, max_length=50)


class UserUpdateRequest(BaseModel):
    """Mise à jour partielle d'un utilisateur ``PATCH /users/{id}``."""

    model_config = ConfigDict(extra="forbid")

    nom: Optional[str] = Field(None, min_length=1, max_length=100)
    prenom: Optional[str] = Field(None, min_length=1, max_length=100)
    telephone: Optional[str] = Field(None, max_length=50)
    is_active: Optional[bool] = None


class UserResponse(BaseModel):
    """DTO utilisateur (ne expose jamais le mot de passe ni l'empreinte)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    nom: str
    prenom: str
    email: EmailStr
    role: RoleEnum
    is_active: bool
    created_at: datetime


class MeResponse(BaseModel):
    """Identité courante (V, C, E ou R) renvoyée par ``GET /me``."""

    id: Optional[int]
    role: RoleEnum
    email: Optional[EmailStr] = None
    nom: Optional[str] = None
    prenom: Optional[str] = None
    is_visitor: bool
    session_token: Optional[str] = None


# ---------------------------------------------------------------------------
# Alias de compatibilité pour les routeurs historiques (même contrat JSON).
# ---------------------------------------------------------------------------
class TokenRefreshRequest(BaseModel):
    """Historique : refresh explicite (le chemin officiel utilise le cookie httpOnly)."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=1)


class OTPVerify(BaseModel):
    """Historique : vérification OTP avec le nom de champ ``otp_code``."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    email: EmailStr
    otp_code: str = Field(..., pattern=r"^\d{6}$", alias="code")


class VisitorSessionResponse(BaseModel):
    """Historique : réponse de création de session visiteuse."""

    session_token: str
    role: RoleEnum = RoleEnum.V
    expires_in_days: int = 30


LoginResponse = TokenResponse
