"""Outils métier réels appelés par l'agent IA via le core-backend.

Contrat : ``docs/CONTRACTS.md`` §5 — ``POST /api/v1/internal/agent/tool``.

L'agent n'écrit **jamais** directement dans PostgreSQL : toutes les opérations
passent par ce module, qui applique les mêmes règles métier et de sécurité que
les endpoints publics. Les codes de rôle sont exactement V / C / E / R.

Tout appel (sauf ``validate_actor`` lui-même) est d'abord authentifié via le
jeton de session/JWT transmis dans ``actor``. Le rôle déclaré par l'appelant est
ignoré : il est toujours redérivé depuis le jeton vérifié et la base de données.
Aucun outil ne fabrique de question, de recommandation, de créneau ou de note.
En cas d'absence de données réelles, l'outil renvoie une liste vide ou une
erreur explicite.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.exceptions import SmartCampusException
from app.core.logging import journaliser
from app.core.security import decode_token
from app.db.models import (
    Candidat,
    Cours,
    Diplome,
    DiplomeSouhaite,
    DossierStatus,
    Enseignant,
    Formation,
    Niveau,
    Notification,
    Preinscription,
    ProfilCandidat,
    QCM,
    Question,
    Recommandation,
    RendezVous,
    Source,
    StatutPreinscription,
    StatutRDV,
    Universite,
    Utilisateur,
    Visiteur,
    typeNotif,
    utc_now,
)
from app.schemas.internal import ToolActor, ToolCallRequest, ToolCallResponse

ROLES_AUTORISES = ("V", "C", "E", "R")


# ---------------------------------------------------------------------------
# Réponses standard
# ---------------------------------------------------------------------------
def _succes(resultat: Dict[str, Any]) -> ToolCallResponse:
    """Construit une réponse d'outil réussie au format du contrat."""
    return ToolCallResponse(ok=True, result=resultat, error=None)


def _echec(code: str, message: str) -> ToolCallResponse:
    """Construit une réponse d'outil en échec (HTTP 200, erreur métier)."""
    return ToolCallResponse(
        ok=False,
        result=None,
        error={"code": code, "message": message},
    )


def _erreur_authentification(raison: Optional[str] = None) -> ToolCallResponse:
    """Mappe toute erreur de validation de jeton vers ``AUTH_002``."""
    message = "AUTH_002 : session ou jeton d'accès invalide"
    if raison:
        message = f"{message} ({raison})"
    journaliser(logging.WARNING, "validate_actor_refuse", code="AUTH_002", raison=raison)
    return _echec("AUTH_002", message)


def _interdit(role: str, roles: Tuple[str, ...]) -> ToolCallResponse:
    return _echec(
        "AUTH_403",
        f"Cet outil nécessite l'un des rôles {', '.join(roles)} (rôle résolu : {role})",
    )


def _enum_valeur(enum_cls: Any, valeur: Any) -> Any:
    """Convertit une valeur en membre d'énumération, sans invention."""
    if valeur is None or valeur == "":
        return None
    for membre in enum_cls:
        if valeur == membre.value or valeur == membre.name:
            return membre
    raise ValueError(f"Valeur invalide pour {enum_cls.__name__}: {valeur}")


def _texte(valeur: Any, max_longueur: int = 500) -> Optional[str]:
    if valeur is None:
        return None
    texte = str(valeur).strip()
    if not texte:
        return None
    return texte[:max_longueur]


def _entier(valeur: Any) -> int:
    if isinstance(valeur, bool):
        raise ValueError("un booléen n'est pas un identifiant")
    return int(valeur)


# ---------------------------------------------------------------------------
# Authentification (source de vérité unique)
# ---------------------------------------------------------------------------
async def validate_actor(db: AsyncSession, actor: ToolActor) -> ToolCallResponse:
    """Vérifie ``actor.session_token`` et renvoie l'identité **dérivée**.

    Deux formes sont acceptées :

    * un jeton de session visiteur (type ``visitor``, durée glissante 30 jours) ;
    * un JWT access (type ``access``, 15 minutes) pour C / E / R.

    Le rôle fourni par l'appelant n'est jamais utilisé. Le jeton transmis est
    renvoyé dans ``result.session_token`` afin que l'agent puisse le réutiliser
    pour ses propres appels (jamais ``X-Internal-Token`` côté navigateur).
    """
    jeton = (actor.session_token or "").strip()
    if not jeton:
        return _erreur_authentification("jeton absent")

    try:
        payload = decode_token(jeton, types=("visitor", "access"))
    except SmartCampusException as exc:
        return _erreur_authentification(exc.message)
    except Exception as exc:  # pragma: no cover - robustesse
        return _erreur_authentification(str(exc))

    type_jeton = payload.get("type")
    try:
        if type_jeton == "visitor":
            identifiant_session = str(payload.get("sub") or "")
            if not identifiant_session:
                return _erreur_authentification("identifiant de session absent")
            visiteur = (
                await db.execute(
                    select(Visiteur).where(Visiteur.sessionToken == identifiant_session)
                )
            ).scalar_one_or_none()
            if visiteur is None:
                return _erreur_authentification("session visiteur inconnue")
            return _succes({
                "role": "V",
                "user_id": None,
                "session_token": jeton,
            })

        if type_jeton == "access":
            try:
                utilisateur_id = int(payload.get("sub"))
            except (TypeError, ValueError):
                return _erreur_authentification("identifiant utilisateur invalide")
            utilisateur = (
                await db.execute(
                    select(Utilisateur).where(Utilisateur.id == utilisateur_id)
                )
            ).scalar_one_or_none()
            if utilisateur is None or not utilisateur.is_active:
                return _erreur_authentification("utilisateur inconnu ou désactivé")
            if utilisateur.date_effacement is not None:
                return _erreur_authentification("donnée effacée (RGPD)")
            role = (
                utilisateur.role.value
                if hasattr(utilisateur.role, "value")
                else str(utilisateur.role)
            )
            if role not in ROLES_AUTORISES or role == "V":
                return _erreur_authentification("rôle invalide")
            # Le rôle est lu en base : actor.role est délibérément ignoré.
            return _succes({
                "role": role,
                "user_id": utilisateur.id,
                "session_token": jeton,
            })

        return _erreur_authentification("type de jeton non accepté")
    except SmartCampusException as exc:
        return _erreur_authentification(exc.message)
    except Exception as exc:  # pragma: no cover - erreur base de données
        journaliser(logging.ERROR, "validate_actor_erreur_interne", raison=str(exc))
        return _echec("AUTH_002", "AUTH_002 : validation impossible")


async def _identite_verifiee(
    db: AsyncSession, requete: ToolCallRequest
) -> Tuple[Optional[Dict[str, Any]], Optional[ToolCallResponse]]:
    resultat = await validate_actor(db, requete.actor)
    if not resultat.ok:
        return None, resultat
    return resultat.result or {}, None


async def _candidat_cible(
    db: AsyncSession,
    identite: Dict[str, Any],
    arguments: Dict[str, Any],
) -> Tuple[Optional[Candidat], Optional[ToolCallResponse]]:
    """Résout le candidat autorisé pour l'identité vérifiée."""
    role = identite["role"]
    if role == "C":
        candidat = (
            await db.execute(
                select(Candidat).where(Candidat.utilisateur_id == identite["user_id"])
            )
        ).scalar_one_or_none()
        if candidat is None:
            return None, _echec("CANDIDATE_001", "Profil candidat introuvable")
        return candidat, None

    brut = arguments.get("candidate_id") or arguments.get("candidat_id")
    if brut is None:
        return None, _echec("AUTH_403", "Un candidate_id explicite est requis pour E/R")
    try:
        candidat_id = _entier(brut)
    except (TypeError, ValueError):
        return None, _echec("VALIDATION_FAILED", "candidate_id invalide")
    candidat = (
        await db.execute(select(Candidat).where(Candidat.id == candidat_id))
    ).scalar_one_or_none()
    if candidat is None:
        return None, _echec("CANDIDATE_001", "Candidat introuvable")
    if role == "E" and candidat.enseignant_affecte_id != identite["user_id"]:
        return None, _echec("CANDIDATE_003", "Ce dossier ne vous est pas affecté")
    return candidat, None


# ---------------------------------------------------------------------------
# Outils en lecture
# ---------------------------------------------------------------------------
async def outil_get_formations(
    db: AsyncSession, identite: Dict[str, Any], requete: ToolCallRequest
) -> ToolCallResponse:
    args = requete.arguments
    stmt = select(Formation)
    universite = _texte(args.get("universite"), 16)
    if universite:
        try:
            universite = _enum_valeur(Universite, universite)
        except ValueError as exc:
            return _echec("VALIDATION_FAILED", str(exc))
        stmt = stmt.where(Formation.universite == universite)
    stmt = stmt.order_by(Formation.nom).limit(min(int(args.get("limit") or 50), 200))
    formations = (await db.execute(stmt)).scalars().all()
    return _succes({"items": [{
        "id": f.id,
        "nom": f.nom,
        "universite": (
            f.universite.value if hasattr(f.universite, "value") else str(f.universite)
        ),
        "description": f.description,
        "objectif": f.objectif,
        "duree": f.duree,
        "debouches": f.debouches,
        "conditionsAdmission": f.conditionsAdmission,
        "prerequis": f.prerequis,
    } for f in formations], "total": len(formations)})


async def outil_get_candidate(
    db: AsyncSession, identite: Dict[str, Any], requete: ToolCallRequest
) -> ToolCallResponse:
    if identite["role"] not in ("C", "E", "R"):
        return _interdit(identite["role"], ("C", "E", "R"))
    candidat, erreur = await _candidat_cible(db, identite, requete.arguments)
    if erreur:
        return erreur
    utilisateur = (
        await db.execute(select(Utilisateur).where(Utilisateur.id == candidat.utilisateur_id))
    ).scalar_one_or_none()
    profil = candidat.profil
    return _succes({
        "id": candidat.id,
        "utilisateur_id": candidat.utilisateur_id,
        "nom": utilisateur.nom if utilisateur else None,
        "prenom": utilisateur.prenom if utilisateur else None,
        "email": utilisateur.email if utilisateur else None,
        "universite": (
            candidat.universite.value
            if hasattr(candidat.universite, "value")
            else str(candidat.universite)
        ),
        "statut_dossier": candidat.statut_dossier.value,
        "enseignant_affecte_id": candidat.enseignant_affecte_id,
        "profil": ({
            "specialites": profil.specialites or [],
            "interets": profil.interets or [],
            "matieres_preferees": profil.matieres_preferees or [],
            "objectif_professionnel": profil.objectif_professionnel,
            "contraintes": profil.contraintes,
        } if profil else {}),
    })


async def outil_generate_qcm(
    db: AsyncSession, identite: Dict[str, Any], requete: ToolCallRequest
) -> ToolCallResponse:
    if identite["role"] not in ("C", "E", "R"):
        return _interdit(identite["role"], ("C", "E", "R"))
    candidat, erreur = await _candidat_cible(db, identite, requete.arguments)
    if erreur:
        return erreur
    qcm = (
        await db.execute(
            select(QCM)
            .where(QCM.candidat_id == candidat.id)
            .order_by(QCM.dateCreation.desc())
        )
    ).scalars().first()
    if qcm is None:
        return _echec("QCM_404", "Aucun QCM réel n'existe pour ce candidat")
    questions = []
    for question in qcm.questions:
        questions.append({
            "id": question.id,
            "question": question.contenu,
            "niveau": question.niveau.value if hasattr(question.niveau, "value") else str(question.niveau),
            "categorie": question.categorie.value if hasattr(question.categorie, "value") else str(question.categorie),
            # Les drapeaux de bonne réponse ne sont jamais exposés.
            "choices": [{"id": r.id, "label": r.contenu} for r in question.reponses],
        })
    return _succes({
        "id": qcm.id,
        "title": "QCM d'orientation",
        "questions": questions,
        "score": qcm.score,
        "datePassation": qcm.datePassation.isoformat() if qcm.datePassation else None,
        "points_forts": qcm.points_forts or [] if identite["role"] in ("E", "R") else [],
        "points_faibles": qcm.points_faibles or [] if identite["role"] in ("E", "R") else [],
    })


async def outil_recommend(
    db: AsyncSession, identite: Dict[str, Any], requete: ToolCallRequest
) -> ToolCallResponse:
    if identite["role"] not in ("C", "E", "R"):
        return _interdit(identite["role"], ("C", "E", "R"))
    candidat, erreur = await _candidat_cible(db, identite, requete.arguments)
    if erreur:
        return erreur
    stmt = select(Recommandation).where(Recommandation.candidat_id == candidat.id)
    recommandations = (await db.execute(stmt.order_by(Recommandation.dateGeneration.desc()))).scalars().all()
    return _succes({"items": [{
        "id": r.id,
        "formation_id": r.formation_id,
        "nom": r.nom,
        "scoreCompatibilite": r.scoreCompatibilite,
        "justification": r.justification,
        "statut": r.statut.value if hasattr(r.statut, "value") else str(r.statut),
        "dateGeneration": r.dateGeneration.isoformat() if r.dateGeneration else None,
    } for r in recommandations]})


# ---------------------------------------------------------------------------
# Outils d'écriture (effets de bord réels, RBAC strict)
# ---------------------------------------------------------------------------
async def outil_update_profile(
    db: AsyncSession, identite: Dict[str, Any], requete: ToolCallRequest
) -> ToolCallResponse:
    if identite["role"] != "C":
        return _interdit(identite["role"], ("C",))
    candidat, erreur = await _candidat_cible(db, identite, requete.arguments)
    if erreur:
        return erreur
    args = requete.arguments
    champs: Dict[str, Tuple[str, Any]] = {
        "dernierDiplomeObtenu": ("dernierDiplomeObtenu", Diplome),
        "anneeObtention": ("anneeObtention", None),
        "diplomeSouhaite": ("diplomeSouhaite", DiplomeSouhaite),
        "niveau": ("niveau", Niveau),
        "cours": ("cours", Cours),
        "sourceConnaissanceUniversite": ("sourceConnaissanceUniversite", Source),
        "specialites": ("specialites", "list"),
        "interets": ("interets", "list"),
        "matieres_preferees": ("matieres_preferees", "list"),
        "objectif_professionnel": ("objectif_professionnel", None),
        "contraintes": ("contraintes", None),
    }
    profil = candidat.profil
    if profil is None:
        profil = ProfilCandidat(candidat_id=candidat.id)
        db.add(profil)
    try:
        for cle, (attribut, convertisseur) in champs.items():
            if cle not in args:
                continue
            valeur = args[cle]
            if convertisseur == "list":
                if not isinstance(valeur, list) or not all(isinstance(v, str) for v in valeur):
                    raise ValueError(f"{cle} doit être une liste de chaînes")
            elif convertisseur is not None:
                valeur = _enum_valeur(convertisseur, valeur)
            elif valeur is not None:
                valeur = _texte(valeur, 2000)
            setattr(profil, attribut, valeur)
    except ValueError as exc:
        return _echec("VALIDATION_FAILED", str(exc))

    candidat.statut_dossier = DossierStatus.PROFIL_ENRICHI
    await db.commit()
    return _succes({
        "candidat_id": candidat.id,
        "statut_dossier": candidat.statut_dossier.value,
    })


async def outil_create_preregistration(
    db: AsyncSession, identite: Dict[str, Any], requete: ToolCallRequest
) -> ToolCallResponse:
    if identite["role"] != "C":
        return _interdit(identite["role"], ("C",))
    candidat, erreur = await _candidat_cible(db, identite, requete.arguments)
    if erreur:
        return erreur
    args = requete.arguments
    if args.get("consentement") is not True:
        return _echec(
            "RGPD_CONSENT_REQUIRED",
            "Consentement explicite requis (consentement=true) avant préinscription",
        )
    version = _texte(args.get("consent_version"), 20)
    if not version:
        return _echec("RGPD_CONSENT_REQUIRED", "La version du texte de consentement est requise")
    try:
        formation_id = _entier(args.get("formation_id"))
    except (TypeError, ValueError):
        return _echec("VALIDATION_FAILED", "formation_id requis et entier")

    formation = (
        await db.execute(select(Formation).where(Formation.id == formation_id))
    ).scalar_one_or_none()
    if formation is None:
        return _echec("FORMATION_404", "Formation introuvable")

    existante = (
        await db.execute(
            select(Preinscription).where(
                Preinscription.candidat_id == candidat.id,
                Preinscription.formation_id == formation_id,
                Preinscription.statut == StatutPreinscription.en_attente,
            )
        )
    ).scalar_one_or_none()
    if existante is not None:
        return _succes({
            "preinscription_id": existante.id,
            "formation_id": formation_id,
            "already_exists": True,
        })

    profil = args.get("candidate_profile") or {}
    interets = profil.get("interets") if isinstance(profil, dict) else None
    if interets is not None and not isinstance(interets, list):
        return _echec("VALIDATION_FAILED", "candidate_profile.interets doit être une liste")
    preinscription = Preinscription(
        candidat_id=candidat.id,
        formation_id=formation_id,
        nom=_texte(args.get("nom") or profil.get("nom"), 100),
        prenom=_texte(args.get("prenom") or profil.get("prenom"), 100),
        email=_texte(args.get("email") or profil.get("email"), 255),
        telephone=_texte(args.get("telephone") or profil.get("telephone"), 255),
        niveau_etudes=_texte(args.get("niveau_etudes") or profil.get("niveau"), 50),
        etablissement_vise=_texte(formation.nom, 50),
        interets=interets or [],
        projet_etudes=_texte(profil.get("objectif_professionnel"), 4000),
        consentement=True,
        consent_at=utc_now(),
        consent_version=version,
        statut=StatutPreinscription.en_attente,
    )
    db.add(preinscription)
    candidat.statut_dossier = DossierStatus.PREINSCRIT
    await db.commit()
    await db.refresh(preinscription)
    return _succes({
        "preinscription_id": preinscription.id,
        "formation_id": formation_id,
        "already_exists": False,
    })


async def outil_assign_teacher(
    db: AsyncSession, identite: Dict[str, Any], requete: ToolCallRequest
) -> ToolCallResponse:
    if identite["role"] != "R":
        return _interdit(identite["role"], ("R",))
    candidat, erreur = await _candidat_cible(db, identite, requete.arguments)
    if erreur:
        return erreur
    try:
        enseignant_user_id = _entier(requete.arguments.get("enseignant_id"))
    except (TypeError, ValueError):
        return _echec("VALIDATION_FAILED", "enseignant_id requis et entier")
    enseignant = (
        await db.execute(
            select(Enseignant).where(Enseignant.utilisateur_id == enseignant_user_id)
        )
    ).scalar_one_or_none()
    if enseignant is None:
        return _echec("TEACHER_404", "Enseignant introuvable")
    utilisateur = (
        await db.execute(
            select(Utilisateur).where(
                Utilisateur.id == enseignant_user_id,
                Utilisateur.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if utilisateur is None:
        return _echec("TEACHER_404", "Enseignant inactif")
    if enseignant.universite != candidat.universite:
        return _echec("VALIDATION_FAILED", "L'enseignant et le candidat doivent être du même établissement")

    candidat.enseignant_affecte_id = enseignant_user_id
    await db.commit()
    return _succes({
        "candidat_id": candidat.id,
        "enseignant_id": enseignant_user_id,
        "enseignant_nom": f"{utilisateur.prenom} {utilisateur.nom}",
    })


async def outil_schedule_appointment(
    db: AsyncSession, identite: Dict[str, Any], requete: ToolCallRequest
) -> ToolCallResponse:
    if identite["role"] not in ("C", "R"):
        return _interdit(identite["role"], ("C", "R"))
    args = requete.arguments
    if args.get("confirmed") is not True:
        return _echec(
            "HITL_REQUIRED",
            "Confirmation humaine explicite requise (confirmed=true) avant création du rendez-vous",
        )
    candidat, erreur = await _candidat_cible(db, identite, args)
    if erreur:
        return erreur

    brute = args.get("date_heure") or args.get("dateHeure")
    if isinstance(brute, datetime):
        date_heure = brute
    elif isinstance(brute, str):
        try:
            date_heure = datetime.fromisoformat(brute.replace("Z", "+00:00"))
        except ValueError:
            return _echec("VALIDATION_FAILED", "date_heure doit être au format ISO 8601")
        if date_heure.tzinfo is not None:
            date_heure = date_heure.astimezone(timezone.utc).replace(tzinfo=None)
    else:
        return _echec("VALIDATION_FAILED", "date_heure requise")
    if date_heure <= datetime.utcnow():
        return _echec("VALIDATION_FAILED", "date_heure doit être dans le futur")

    enseignant_user_id = args.get("enseignant_id") or candidat.enseignant_affecte_id
    if enseignant_user_id is None:
        return _echec("TEACHER_404", "Aucun enseignant affecté à ce candidat")
    try:
        enseignant_user_id = _entier(enseignant_user_id)
    except (TypeError, ValueError):
        return _echec("VALIDATION_FAILED", "enseignant_id invalide")
    enseignant = (
        await db.execute(
            select(Enseignant).where(Enseignant.utilisateur_id == enseignant_user_id)
        )
    ).scalar_one_or_none()
    if enseignant is None:
        return _echec("TEACHER_404", "Enseignant introuvable")
    # `candidats.enseignant_affecte_id` et les arguments agent utilisent un id
    # UTILISATEUR, alors que `rendez_vous.enseignant_id` pointe vers
    # `enseignants.id` : la conversion est obligatoire avant toute écriture.
    enseignant_rdv_id = enseignant.id

    conflit = (
        await db.execute(
            select(RendezVous).where(
                RendezVous.enseignant_id == enseignant_rdv_id,
                RendezVous.dateHeure == date_heure,
                RendezVous.statut != StatutRDV.Annule,
            )
        )
    ).scalar_one_or_none()
    if conflit is not None:
        return _echec("RDV_CONFLICT", "Ce créneau est déjà réservé pour l'enseignant")

    preinscription = (
        await db.execute(
            select(Preinscription)
            .where(
                Preinscription.candidat_id == candidat.id,
                Preinscription.statut.in_(
                    (StatutPreinscription.en_attente, StatutPreinscription.accepte)
                ),
            )
            .order_by(Preinscription.dateCreation.desc())
        )
    ).scalars().first()

    rendez_vous = RendezVous(
        candidat_id=candidat.id,
        enseignant_id=enseignant_rdv_id,
        preinscription_id=preinscription.id if preinscription else None,
        dateHeure=date_heure,
        date_proposee=date_heure,
        statut=StatutRDV.confirme,
        salleOuLien=_texte(args.get("salleOuLien"), 255) or "En ligne via Google Meet",
        observations=_texte(args.get("observations"), 2000),
    )
    db.add(rendez_vous)
    candidat.statut_dossier = DossierStatus.ENTRETIEN_PLANIFIE
    await db.commit()
    await db.refresh(rendez_vous)
    return _succes({
        "rendez_vous_id": rendez_vous.id,
        "candidat_id": candidat.id,
        "enseignant_id": enseignant_user_id,
        "enseignant_record_id": enseignant_rdv_id,
        "date_heure": rendez_vous.dateHeure.isoformat(),
        "statut": rendez_vous.statut.value,
        "salleOuLien": rendez_vous.salleOuLien,
    })


async def outil_escalate(
    db: AsyncSession, identite: Dict[str, Any], requete: ToolCallRequest
) -> ToolCallResponse:
    motif = _texte(requete.arguments.get("reason") or requete.arguments.get("motif"), 2000)
    if not motif:
        return _echec("VALIDATION_FAILED", "Un motif d'escalade est requis")
    responsables = (
        await db.execute(
            select(Utilisateur).where(
                Utilisateur.role == "R",
                Utilisateur.is_active.is_(True),
                Utilisateur.date_effacement.is_(None),
            )
        )
    ).scalars().all()
    if not responsables:
        return _echec("USER_404", "Aucun Responsable actif pour recevoir l'escalade")
    notifications = []
    for responsable in responsables:
        notification = Notification(
            utilisateur_id=responsable.id,
            type=typeNotif.Annonce,
            contenu=f"Escalade IA (rôle {identite['role']}) : {motif}",
        )
        db.add(notification)
        notifications.append(notification)
    await db.commit()
    return _succes({
        "notifications_crees": len(notifications),
        "destinataires": [n.utilisateur_id for n in notifications],
    })


OUTILS = {
    "update_profile": outil_update_profile,
    "create_preregistration": outil_create_preregistration,
    "generate_qcm": outil_generate_qcm,
    "recommend": outil_recommend,
    "assign_teacher": outil_assign_teacher,
    "schedule_appointment": outil_schedule_appointment,
    "escalate": outil_escalate,
    "get_candidate": outil_get_candidate,
    "get_formations": outil_get_formations,
}


async def dispatcher_outil(db: AsyncSession, requete: ToolCallRequest) -> ToolCallResponse:
    """Aiguille un appel d'outil vers son implémentation et trace l'appel.

    L'identité est toujours vérifiée avant l'exécution. Un outil inconnu ou
    indisponible renvoie une erreur explicite ``TOOL_UNSUPPORTED`` (HTTP 200,
    erreur métier) plutôt qu'une exception 500.
    """
    if requete.tool == "validate_actor":
        return await validate_actor(db, requete.actor)

    identite, erreur = await _identite_verifiee(db, requete)
    if erreur:
        return erreur

    handler = OUTILS.get(requete.tool)
    if handler is None:
        journaliser(
            logging.WARNING,
            "outil_agent_non_implemente",
            outil=requete.tool,
            role_resolu=identite.get("role"),
        )
        return _echec(
            "TOOL_UNSUPPORTED",
            f"L'outil '{requete.tool}' n'est pas disponible dans le core-backend",
        )

    try:
        return await handler(db, identite, requete)
    except Exception as exc:  # pragma: no cover - robustesse
        journaliser(
            logging.ERROR,
            "outil_agent_erreur_interne",
            outil=requete.tool,
            raison=str(exc),
        )
        return _echec("TOOL_INTERNAL_ERROR", f"Échec de l'outil '{requete.tool}'")
