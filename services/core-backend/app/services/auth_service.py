"""Services d'authentification : sessions visiteurs, OTP, jetons et conversion.

Toutes les écritures de jetons sont atomiques et hachées :

* un access token JWT vit 15 minutes ;
* un refresh token JWT vit 7 jours et est stocké en base sous forme
  d'empreinte bcrypt (coût 12) + empreinte SHA-256 de recherche ;
* chaque usage du refresh token le révoque et en émet un nouveau (rotation) ;
* le jeton visiteur est un JWT glissant de 30 jours, stocké en cookie httpOnly.

La conversion visiteur → candidat (section 6.8 du DOCX) rattache en une seule
transaction le nouveau compte à la conversation, aux QCM, aux recommandations,
aux préinscriptions et aux rendez-vous.
"""

import hashlib
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from fastapi import Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.api.deps import AuthenticatedEntity
from app.core.config import settings
from app.core.exceptions import (
    CandidateAlreadyExistsException,
    InvalidCredentialsException,
    OTPInvalidException,
    RefreshTokenInvalidException,
    UnauthorizedException,
)
from app.core.http_client import post_json
from app.core.logging import journaliser
from app.core.security import (
    create_access_token,
    create_refresh_token,
    create_visitor_session_token,
    decode_token,
    get_password_hash,
    hash_token,
    verify_password,
    verify_token_hash,
)
from app.db.models import (
    Candidat,
    Conversation,
    DossierStatus,
    OTPChallenge,
    Preinscription,
    QCM,
    RendezVous,
    Recommandation,
    RefreshToken,
    RoleEnum,
    Utilisateur,
    Visiteur,
)


def poser_cookies(
    response: Response,
    access_token: Optional[str] = None,
    refresh_token: Optional[str] = None,
    session_token: Optional[str] = None,
) -> None:
    """Pose les cookies httpOnly / Secure / SameSite=Strict exigés par le DOCX."""
    commun = {
        "httponly": True,
        "secure": settings.cookie_secure,
        "samesite": settings.COOKIE_SAMESITE,
        "path": "/",
    }
    if settings.COOKIE_DOMAIN:
        commun["domain"] = settings.COOKIE_DOMAIN
    if access_token is not None:
        response.set_cookie(
            "access_token", access_token, max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, **commun
        )
    if refresh_token is not None:
        response.set_cookie(
            "refresh_token", refresh_token,
            max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400, **commun
        )
    if session_token is not None:
        response.set_cookie(
            "visitor_session", session_token,
            max_age=settings.VISITOR_SESSION_EXPIRE_DAYS * 86400, **commun
        )


def supprimer_cookies(response: Response) -> None:
    """Supprime les trois cookies de session à la déconnexion."""
    for cle in ("access_token", "refresh_token", "visitor_session"):
        response.delete_cookie(cle, path="/")


async def creer_session_visiteur(
    db: AsyncSession, ip: Optional[str] = None, reponse: Optional[Response] = None
) -> Tuple[Visiteur, str]:
    """Crée une session visiteuse (V) et son jeton glissant de 30 jours."""
    identifiant = f"sess_{uuid.uuid4()}"
    visiteur = Visiteur(sessionToken=identifiant, ip_address=ip, dateVisite=datetime.now(timezone.utc))
    db.add(visiteur)
    await db.flush()
    jeton = create_visitor_session_token(identifiant)
    if reponse is not None:
        poser_cookies(reponse, session_token=jeton)
    return visiteur, jeton


async def renouveler_session_visiteur(
    db: AsyncSession, session_token: str, reponse: Response
) -> Optional[str]:
    """Fait glisser la fenêtre de 30 jours si la session est valide et active."""
    try:
        payload = decode_token(session_token, types=("visitor",))
    except Exception:
        return None
    identifiant = str(payload.get("sub"))
    visiteur = (
        await db.execute(select(Visiteur).where(Visiteur.sessionToken == identifiant))
    ).scalar_one_or_none()
    if visiteur is None:
        return None
    visiteur.dateVisite = datetime.now(timezone.utc)
    jeton = create_visitor_session_token(identifiant)
    poser_cookies(reponse, session_token=jeton)
    return jeton


async def creer_otp(
    db: AsyncSession, email: str, session_token: Optional[str] = None
) -> str:
    """Génère un OTP à 6 chiffres, le hache en base et déclenche l'email."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge = OTPChallenge(
        email=email.lower(),
        code_hash=hash_token(code),
        session_token=session_token,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    db.add(challenge)
    await db.flush()
    try:
        await post_json(
            f"{settings.NOTIFICATION_SERVICE_URL}/internal/email",
            {
                "to": email,
                "template": "otp",
                "context": {"code": code},
                "language": "fr",
            },
            timeout=5.0,
        )
    except Exception as exc:  # pragma: no cover - service externe
        journaliser(logging.WARNING, "otp_email_indisponible", raison=str(exc))
    return code


async def verifier_otp(
    db: AsyncSession, email: str, code: str, session_token: Optional[str] = None
) -> OTPChallenge:
    """Vérifie le code OTP le plus récent (10 min, 5 essais), puis le consomme."""
    challenge = (
        await db.execute(
            select(OTPChallenge)
            .where(OTPChallenge.email == email.lower(), OTPChallenge.consomme.is_(False))
            .order_by(OTPChallenge.created_at.desc())
        )
    ).scalars().first()
    if challenge is None:
        raise OTPInvalidException()
    if challenge.expires_at < datetime.now(timezone.utc) or challenge.tentatives >= 5:
        raise OTPInvalidException()
    if not verify_token_hash(code, challenge.code_hash):
        challenge.tentatives += 1
        await db.flush()
        raise OTPInvalidException()
    challenge.consomme = True
    if session_token:
        visiteur = (
            await db.execute(select(Visiteur).where(Visiteur.sessionToken == session_token))
        ).scalar_one_or_none()
        if visiteur is not None:
            visiteur.email_verifie = email.lower()
    await db.flush()
    return challenge


async def authentifier(db: AsyncSession, email: str, mot_de_passe: str) -> Utilisateur:
    """Vérifie les identifiants (C/E/R) et renvoie l'utilisateur."""
    utilisateur = (
        await db.execute(select(Utilisateur).where(Utilisateur.email == email.lower()))
    ).scalar_one_or_none()
    if utilisateur is None or not verify_password(mot_de_passe, utilisateur.motDePasse):
        raise InvalidCredentialsException()
    if not utilisateur.is_active:
        raise UnauthorizedException("Compte désactivé")
    return utilisateur


async def emettre_jetons(
    db: AsyncSession, utilisateur: Utilisateur, reponse: Optional[Response] = None
) -> Dict[str, Any]:
    """Émet access + refresh, stocke le refresh haché et pose les cookies."""
    access = create_access_token(str(utilisateur.id), utilisateur.role.value)
    refresh = create_refresh_token(str(utilisateur.id), utilisateur.role.value)
    db.add(RefreshToken(
        utilisateur_id=utilisateur.id,
        token_hash=hash_token(refresh),
        lookup_hash=hashlib.sha256(refresh.encode("utf-8")).hexdigest(),
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    ))
    await db.flush()
    if reponse is not None:
        poser_cookies(reponse, access_token=access, refresh_token=refresh)
    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "Bearer",
        "user_id": utilisateur.id,
        "nom": utilisateur.nom,
        "prenom": utilisateur.prenom,
        "email": utilisateur.email,
        "role": utilisateur.role,
    }


async def rotated_refresh(
    db: AsyncSession, jeton: str, reponse: Optional[Response] = None
) -> Dict[str, Any]:
    """Applique la rotation : révocation de l'ancien jeton + nouveaux jetons."""
    payload = decode_token(jeton, types=("refresh",))
    lookup = hashlib.sha256(jeton.encode("utf-8")).hexdigest()
    enregistrement = (
        await db.execute(select(RefreshToken).where(RefreshToken.lookup_hash == lookup))
    ).scalar_one_or_none()
    if (
        enregistrement is None
        or enregistrement.revoked_at is not None
        or enregistrement.expires_at < datetime.now(timezone.utc)
        or not verify_token_hash(jeton, enregistrement.token_hash)
    ):
        raise RefreshTokenInvalidException()
    utilisateur = (
        await db.execute(select(Utilisateur).where(Utilisateur.id == enregistrement.utilisateur_id))
    ).scalar_one_or_none()
    if utilisateur is None or not utilisateur.is_active:
        raise RefreshTokenInvalidException()
    enregistrement.revoked_at = datetime.now(timezone.utc)
    return await emettre_jetons(db, utilisateur, reponse)


async def revoquer_refresh(db: AsyncSession, jeton: Optional[str]) -> None:
    """Révoque le refresh token courant (déconnexion)."""
    if not jeton:
        return
    lookup = hashlib.sha256(jeton.encode("utf-8")).hexdigest()
    enregistrement = (
        await db.execute(select(RefreshToken).where(RefreshToken.lookup_hash == lookup))
    ).scalar_one_or_none()
    if enregistrement is not None:
        enregistrement.revoked_at = datetime.now(timezone.utc)
        await db.flush()


async def convertir_visiteur(
    db: AsyncSession,
    session_token: str,
    email: str,
    nom: str,
    prenom: str,
    mot_de_passe: Optional[str] = None,
) -> Candidat:
    """Convertit une session V vérifiée en compte candidat C (transaction unique)."""
    visiteur = (
        await db.execute(
            select(Visiteur)
            .where(Visiteur.sessionToken == session_token)
            .options(selectinload(Visiteur.conversations))
        )
    ).scalar_one_or_none()
    if visiteur is None:
        raise UnauthorizedException("Session visiteur introuvable")
    if not visiteur.email_verifie or visiteur.email_verifie != email.lower():
        raise OTPInvalidException("L'email doit être vérifié par OTP avant conversion")
    if (
        await db.execute(select(Utilisateur).where(Utilisateur.email == email.lower()))
    ).scalar_one_or_none():
        raise CandidateAlreadyExistsException()

    mot_de_passe = mot_de_passe or secrets.token_urlsafe(16)
    utilisateur = Utilisateur(
        nom=nom,
        prenom=prenom,
        email=email.lower(),
        motDePasse=get_password_hash(mot_de_passe),
        role=RoleEnum.C,
        is_active=True,
    )
    db.add(utilisateur)
    await db.flush()
    candidat = Candidat(
        utilisateur_id=utilisateur.id,
        universite="IIT",
        statut_dossier=DossierStatus.ENTRETIEN_REALISE,
    )
    db.add(candidat)
    await db.flush()

    visiteur.converted_candidat_id = candidat.id
    for conversation in visiteur.conversations:
        conversation.utilisateur_id = utilisateur.id
        conversation.candidat_id = candidat.id
    # Rattachement des objets créés pendant la phase visiteur.
    for modele, filtre in (
        (Preinscription, Preinscription.visiteur_id == visiteur.id),
        (QCM, QCM.candidat_id.is_(None)),
        (RendezVous, RendezVous.candidat_id.is_(None)),
        (Recommandation, Recommandation.candidat_id.is_(None)),
    ):
        objets = (await db.execute(select(modele).where(filtre))).scalars().all()
        for objet in objets:
            if hasattr(objet, "candidat_id"):
                objet.candidat_id = candidat.id
    await db.flush()

    try:
        await post_json(
            f"{settings.NOTIFICATION_SERVICE_URL}/internal/email",
            {
                "to": email,
                "template": "compte_cree",
                "context": {"email": email, "mot_de_passe": mot_de_passe},
                "language": "fr",
            },
            timeout=5.0,
        )
    except Exception as exc:  # pragma: no cover - service externe
        journaliser(logging.WARNING, "email_creation_compet_indisponible", raison=str(exc))
    return candidat
