"""QCM adaptatif.

Les questions et la synthèse pédagogique sont dérivées exclusivement de
données persistées : banque de questions/answers déjà évaluées pour la même
formation et le même niveau, ou, à défaut, questions/réponses FAQ ingérées
depuis les documents officiels pour cette formation. Aucun contenu n'est
inventé : en l'absence de source réelle, la génération échoue explicitement.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.api.deps import AuthenticatedEntity, get_current_entity
from app.core.casbin_enforcer import verify_teacher_assignment
from app.core.exceptions import SmartCampusException
from app.db.base import get_db
from app.db.models import (
    Candidat,
    Categorie,
    FAQ,
    Formation,
    NiveauQSM,
    Preinscription,
    QCM,
    Question,
    Reponse,
)
from app.schemas.qcm import (
    QCMResponse,
    QCMSubmitAnswersRequest,
    QCMResultResponse,
    QuestionDTO,
    ReponseDTO,
)

router = APIRouter(prefix="/qcm", tags=["QCM Adaptatif"])


class QCMGeneratePayload(BaseModel):
    """Corps accepté : un identifiant de préinscription réel, ou une formation
    dont le backend résout la préinscription persistée de l'appelant.

    Aucun identifiant n'est inventé : sans correspondance persistée, la route
    répond 404 ``PREINSCRIPTION_001`` / 422 ``QCM_006``.
    """

    model_config = ConfigDict(extra="forbid")

    preinscription_id: Optional[int] = Field(None, gt=0)
    formation_id: Optional[int] = Field(None, gt=0)
    niveau: NiveauQSM = NiveauQSM.Intermediaire
    nombre_questions: int = Field(3, ge=1, le=10)

    @model_validator(mode="after")
    def _cible_reelle(self) -> "QCMGeneratePayload":
        if (self.preinscription_id is None) == (self.formation_id is None):
            raise ValueError("fournir exactement preinscription_id ou formation_id")
        return self


def _normalise(texte: Optional[str]) -> str:
    """Normalise un texte persistant pour détecter les doublons."""
    return " ".join((texte or "").split()).casefold()


def _categorie_depuis_formation(formation: Optional[Formation]) -> Categorie:
    """Classe une question issue de la FAQ selon la formation réellement ingérée."""
    nom = _normalise(formation.nom if formation else None)
    if any(mot in nom for mot in ("informatique", "génie", "genie", "digital", "data", "système", "systeme")):
        return Categorie.Algorithmique
    if any(
        mot in nom
        for mot in ("gestion", "business", "finance", "comptab", "marketing", "économ", "econom", "droit", "logistique")
    ):
        return Categorie.gestionEtEconomie
    return Categorie.logiquetMath


def _options_uniques(reponses: List[Reponse]) -> List[Tuple[str, bool]]:
    """Déduplique les propositions persistantes sans inventer de distracteur."""
    options: List[Tuple[str, bool]] = []
    vus: set[str] = set()
    for reponse in reponses:
        texte = (reponse.contenu or "").strip()
        cle = _normalise(texte)
        if not texte or cle in vus:
            continue
        vus.add(cle)
        options.append((texte, bool(reponse.estCorrecte)))
    return options


async def _banque_questions(
    db: AsyncSession,
    pre: Preinscription,
    niveau: NiveauQSM,
    nombre_max: int,
) -> List[Tuple[str, Categorie, List[Tuple[str, bool]]]]:
    """Construit la banque à partir de données réellement persistées.

    Ordre de priorité :
    1. questions/answers déjà persistées pour la formation et le niveau ;
    2. FAQ de la formation (ou de son établissement) issue de l'ingestion
       documentaire, les distracteurs étant d'autres réponses persistées.
    """
    banque: List[Tuple[str, Categorie, List[Tuple[str, bool]]]] = []

    stmt = (
        select(Question)
        .join(QCM, Question.qcm_id == QCM.id)
        .where(QCM.formation_id == pre.formation_id, Question.niveau == niveau)
        .options(selectinload(Question.reponses))
        .order_by(Question.id)
        .limit(max(nombre_max * 3, 12))
    )
    questions = (await db.execute(stmt)).scalars().all()
    for question in questions:
        options = _options_uniques(question.reponses)
        correctes = [option for option in options if option[1]]
        if len(options) < 2 or len(correctes) != 1:
            continue
        banque.append((question.contenu, question.categorie or Categorie.logiquetMath, options))
        if len(banque) >= nombre_max:
            return banque

    if banque:
        return banque

    formation = (
        await db.execute(select(Formation).where(Formation.id == pre.formation_id))
    ).scalar_one_or_none()

    faq_stmt = (
        select(FAQ)
        .where(FAQ.formation_id == pre.formation_id, FAQ.question.isnot(None), FAQ.reponse.isnot(None))
        .order_by(FAQ.id)
        .limit(60)
    )
    faqs = (await db.execute(faq_stmt)).scalars().all()
    if not faqs and formation is not None:
        faq_stmt = (
            select(FAQ)
            .where(
                FAQ.universite == formation.universite,
                FAQ.formation_id.is_(None),
                FAQ.question.isnot(None),
                FAQ.reponse.isnot(None),
            )
            .order_by(FAQ.id)
            .limit(60)
        )
        faqs = (await db.execute(faq_stmt)).scalars().all()

    reponses_faq: List[str] = []
    for faq in faqs:
        texte = (faq.reponse or "").strip()
        cle = _normalise(texte)
        if texte and cle not in {_normalise(r) for r in reponses_faq}:
            reponses_faq.append(texte)

    categorie = _categorie_depuis_formation(formation)
    for faq in faqs:
        question_texte = (faq.question or "").strip()
        bonne_reponse = (faq.reponse or "").strip()
        if not question_texte or not bonne_reponse:
            continue
        # Les distracteurs sont d'autres réponses officiellement ingérées.
        distracteurs = [r for r in reponses_faq if _normalise(r) != _normalise(bonne_reponse)][:2]
        if not distracteurs:
            continue
        banque.append(
            (question_texte, categorie, [(bonne_reponse, True)] + [(r, False) for r in distracteurs])
        )
        if len(banque) >= nombre_max:
            break
    return banque


async def _charger_qcm(db: AsyncSession, qcm_id: int) -> QCM:
    """Charge un QCM avec ses réponses et son dossier d'origine (périmètre)."""
    stmt = (
        select(QCM)
        .where(QCM.id == qcm_id)
        .options(
            selectinload(QCM.questions).selectinload(Question.reponses),
            selectinload(QCM.preinscription).selectinload(Preinscription.candidat),
        )
    )
    qcm = (await db.execute(stmt)).scalar_one_or_none()
    if qcm is None:
        raise SmartCampusException(404, "QCM_001", "QCM introuvable")
    return qcm


def _verifier_perimetre(entity: AuthenticatedEntity, qcm: QCM) -> None:
    """Applique le périmètre V / C / E / R sur le QCM persistant."""
    preinscription = qcm.preinscription
    if preinscription is None:
        raise SmartCampusException(404, "QCM_001", "QCM introuvable")
    if entity.role == "R":
        return
    if entity.role == "E":
        verify_teacher_assignment(
            entity.user_id,
            preinscription.candidat.enseignant_affecte_id if preinscription.candidat else None,
        )
        return
    if entity.is_visitor or entity.role == "V":
        if entity.visitor_id is None or preinscription.visiteur_id != entity.visitor_id:
            raise SmartCampusException(404, "QCM_001", "QCM introuvable")
        return
    if entity.role == "C":
        if not preinscription.candidat or preinscription.candidat.utilisateur_id != entity.user_id:
            raise SmartCampusException(404, "QCM_001", "QCM introuvable")
        return
    raise SmartCampusException(403, "QCM_003", "Accès interdit à ce QCM")


def _synthese_depuis_reponses(qcm: QCM) -> Tuple[List[str], List[str], Optional[str]]:
    """Synthèse calculée uniquement à partir des réponses enregistrées."""
    par_categorie: Dict[str, List[int]] = {}
    for question in qcm.questions:
        categorie = question.categorie.value if hasattr(question.categorie, "value") else str(question.categorie)
        total, correctes = par_categorie.setdefault(categorie, [0, 0])
        par_categorie[categorie][0] = total + 1
        if any(r.estSelectionne and r.estCorrecte for r in question.reponses):
            par_categorie[categorie][1] = correctes + 1

    points_forts = [
        f"{categorie} : {correctes}/{total} bonne(s) réponse(s)."
        for categorie, (total, correctes) in sorted(par_categorie.items())
        if correctes > 0
    ]
    points_faibles = [
        f"{categorie} : {total - correctes}/{total} réponse(s) à revoir."
        for categorie, (total, correctes) in sorted(par_categorie.items())
        if total > correctes
    ]
    recommandation = None
    if points_faibles:
        categories = ", ".join(
            categorie for categorie, (total, correctes) in sorted(par_categorie.items()) if total > correctes
        )
        recommandation = f"Reprendre en entretien : {categories}."
    return points_forts, points_faibles, recommandation


@router.post("", response_model=QCMResponse, summary="Générer un QCM ciblé selon le profil et la formation")
async def generate_qcm(
    req: QCMGeneratePayload,
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db),
):
    """Génère un QCM à partir de la banque persistée de la préinscription."""
    if req.formation_id is not None and entity.role not in {"V", "C"}:
        raise SmartCampusException(
            422,
            "QCM_006",
            "formation_id nécessite un visiteur ou un candidat ; fournir preinscription_id",
            [{"field": "formation_id", "value": req.formation_id}],
        )

    if req.preinscription_id is not None:
        pre_stmt = select(Preinscription).where(Preinscription.id == req.preinscription_id)
    else:
        # Résolution d'une préinscription réellement persistée pour cette formation.
        pre_stmt = select(Preinscription).where(Preinscription.formation_id == req.formation_id)

    if entity.role == "V":
        pre_stmt = pre_stmt.where(Preinscription.visiteur_id == entity.visitor_id)
    elif entity.role == "C":
        pre_stmt = pre_stmt.join(Candidat).where(Candidat.utilisateur_id == entity.user_id)
    elif entity.role == "E":
        pre_stmt = pre_stmt.join(Candidat).where(Candidat.enseignant_affecte_id == entity.user_id)

    pre_stmt = pre_stmt.order_by(Preinscription.dateCreation.desc()).limit(1)
    pre = (await db.execute(pre_stmt)).scalars().first()
    if pre is None:
        raise SmartCampusException(404, "PREINSCRIPTION_001", "Préinscription introuvable")

    deja = await db.execute(select(QCM).where(QCM.preinscription_id == pre.id))
    if deja.scalar_one_or_none():
        raise SmartCampusException(409, "QCM_001", "QCM déjà généré pour cette préinscription")

    niveau = req.niveau or NiveauQSM.Intermediaire
    banque = await _banque_questions(db, pre, niveau, req.nombre_questions)
    if not banque:
        raise SmartCampusException(
            422,
            "QCM_002",
            "Aucune question persistée pour cette formation et ce niveau",
            [{"formation_id": pre.formation_id, "niveau": niveau.value}],
        )

    qcm = QCM(
        preinscription_id=pre.id,
        candidat_id=pre.candidat_id,
        formation_id=pre.formation_id,
        niveau=niveau,
        score=0.0,
    )
    db.add(qcm)
    await db.flush()
    date_creation = qcm.dateCreation

    questions_dto: List[QuestionDTO] = []
    for contenu, categorie, options in banque[: req.nombre_questions]:
        question = Question(
            qcm_id=qcm.id,
            contenu=contenu,
            niveau=niveau,
            categorie=categorie,
        )
        db.add(question)
        await db.flush()

        reponses_dto: List[ReponseDTO] = []
        for texte, est_correcte in options:
            reponse = Reponse(
                question_id=question.id,
                contenu=texte,
                estCorrecte=est_correcte,
            )
            db.add(reponse)
            await db.flush()
            if est_correcte:
                question.correctReponseId = reponse.id
            reponses_dto.append(ReponseDTO(id=reponse.id, contenu=reponse.contenu))

        questions_dto.append(
            QuestionDTO(
                id=question.id,
                contenu=question.contenu,
                niveau=question.niveau,
                categorie=question.categorie,
                reponses=reponses_dto,
            )
        )

    await db.commit()
    return QCMResponse(
        id=qcm.id,
        preinscription_id=pre.id,
        niveau=niveau,
        score=0.0,
        dateCreation=date_creation,
        datePassation=None,
        questions=questions_dto,
    )


@router.get("/{qcm_id}", response_model=QCMResponse, summary="Consulter les questions d'un QCM (sans les bonnes réponses)")
async def get_qcm(
    qcm_id: int,
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db),
):
    qcm = await _charger_qcm(db, qcm_id)
    _verifier_perimetre(entity, qcm)

    questions_dto = [
        QuestionDTO(
            id=question.id,
            contenu=question.contenu,
            niveau=question.niveau,
            categorie=question.categorie,
            reponses=[ReponseDTO(id=r.id, contenu=r.contenu) for r in question.reponses],
        )
        for question in qcm.questions
    ]
    return QCMResponse(
        id=qcm.id,
        preinscription_id=qcm.preinscription_id,
        niveau=qcm.niveau,
        score=qcm.score,
        dateCreation=qcm.dateCreation,
        datePassation=qcm.datePassation,
        questions=questions_dto,
    )


@router.post("/{qcm_id}/answers", summary="Soumettre les réponses au QCM et calculer le score")
async def submit_qcm_answers(
    qcm_id: int,
    req: QCMSubmitAnswersRequest,
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db),
):
    qcm = await _charger_qcm(db, qcm_id)
    _verifier_perimetre(entity, qcm)
    if qcm.datePassation is not None:
        raise SmartCampusException(409, "QCM_003", "Ce QCM a déjà été évalué")

    questions_par_id = {question.id: question for question in qcm.questions}
    choix: Dict[int, int] = {}
    for item in req.reponses:
        try:
            question_id = int(item["question_id"])
            reponse_id = int(item["reponse_id"])
        except (KeyError, TypeError, ValueError):
            raise SmartCampusException(
                422,
                "QCM_004",
                "Réponse invalide : question_id et reponse_id sont requis",
                [{"field": "reponses", "value": str(item)}],
            )
        if question_id in choix:
            raise SmartCampusException(
                422, "QCM_004", "Question soumise plusieurs fois", [{"field": "question_id", "value": question_id}]
            )
        question = questions_par_id.get(question_id)
        if question is None or reponse_id not in {r.id for r in question.reponses}:
            raise SmartCampusException(
                422,
                "QCM_004",
                "La réponse ne correspond pas à une question de ce QCM",
                [{"question_id": question_id, "reponse_id": reponse_id}],
            )
        choix[question_id] = reponse_id

    correct_count = 0
    for question in qcm.questions:
        selected = choix.get(question.id)
        for reponse in question.reponses:
            reponse.estSelectionne = reponse.id == selected
            if reponse.estSelectionne and reponse.estCorrecte:
                correct_count += 1

    total_q = len(qcm.questions)
    score_pct = round((correct_count / max(total_q, 1)) * 100, 2)
    qcm.score = score_pct
    qcm.datePassation = datetime.now(timezone.utc)
    points_forts, points_faibles, recommandation = _synthese_depuis_reponses(qcm)
    qcm.points_forts = points_forts
    qcm.points_faibles = points_faibles
    qcm.recommandations_entretien = recommandation

    await db.commit()
    return {"status": "success", "score": score_pct, "message": "Réponses enregistrées avec succès"}


@router.get("/{qcm_id}/result", response_model=QCMResultResponse, summary="Résultats du QCM (Score seul pour Candidat, Détail pour Enseignant/Responsable)")
async def get_qcm_result(
    qcm_id: int,
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db),
):
    qcm = await _charger_qcm(db, qcm_id)
    _verifier_perimetre(entity, qcm)
    if qcm.datePassation is None:
        raise SmartCampusException(422, "QCM_005", "Ce QCM n'a pas encore été évalué")

    correct = sum(1 for q in qcm.questions for r in q.reponses if r.estSelectionne and r.estCorrecte)
    score = round((correct / max(len(qcm.questions), 1)) * 100, 2)
    points_forts, points_faibles, recommandation = _synthese_depuis_reponses(qcm)

    # Table 34 : le candidat (et le visiteur) ne reçoit que son score.
    if entity.role not in {"E", "R"}:
        points_forts, points_faibles, recommandation = [], [], None

    return QCMResultResponse(
        qcm_id=qcm.id,
        score=score,
        points_forts=points_forts,
        points_faibles=points_faibles,
        recommandations_entretien=recommandation,
        datePassation=qcm.datePassation,
    )
