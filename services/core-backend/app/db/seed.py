"""Amorçage minimal et idempotent de la base de données.

Ce script ne crée que les comptes nécessaires au démarrage :

* le ``Responsable`` (R), à périmètre global IIT **et** ISB — il remplace
  l'ancien gestionnaire unifié du DOCX, sans rôle distinct supplémentaire ;
* un ``Enseignant`` (E) de démonstration **uniquement si**
  ``SEED_DEMO_TEACHER=true`` et que ses identifiants sont fournis par
  l'environnement. Aucun mot de passe de démonstration n'est codé en dur.

**Aucun catalogue de formations, tarif, spécialité, programme ou matière n'est
inséré ici.** Les faits officiels (tarifs, durées, descriptions, prérequis,
spécialités, matières) proviennent exclusivement des documents officiels
crawlés puis ingérés via ``POST /api/v1/internal/structured/upsert``
(voir ``docs/CONTRACTS.md``). Toute valeur inventée localement est interdite.

L'amorçage est ignoré en mode ``TESTING`` : les tests créent leurs propres
données dans SQLite et ne dépendent pas de PostgreSQL.
"""

import logging

from app.core.config import settings
from app.core.security import get_password_hash
from app.db.base import Base, SyncSessionLocal, sync_engine
from app.db.models import (
    Departement,
    Enseignant,
    Grade,
    Responsable,
    RoleEnum,
    Universite,
    Utilisateur,
)

logger = logging.getLogger("smartcampus.seed")


def seed_database() -> None:
    """Crée le schéma puis insère uniquement R et E s'ils n'existent pas."""
    if settings.TESTING:
        logger.info("Mode test : amorçage ignoré (SQLite géré par les fixtures)")
        return
    logger.info("Création des tables manquantes")
    Base.metadata.create_all(bind=sync_engine)

    session = SyncSessionLocal()
    try:
        # 1. Responsable unifié : il gère IIT **et** ISB (rôle R uniquement).
        responsable_user = (
            session.query(Utilisateur)
            .filter_by(email=settings.FIRST_RESPONSABLE_EMAIL)
            .first()
        )
        if not responsable_user:
            logger.info("Création du compte Responsable initial")
            responsable_user = Utilisateur(
                nom="Responsable",
                prenom="Plateforme",
                email=settings.FIRST_RESPONSABLE_EMAIL,
                motDePasse=get_password_hash(settings.FIRST_RESPONSABLE_PASSWORD),
                telephone="+21674000000",
                role=RoleEnum.R,
                is_active=True,
            )
            session.add(responsable_user)
            session.flush()
            session.add(Responsable(
                utilisateur_id=responsable_user.id,
                universite=Universite.IIT,  # le rôle R couvre aussi ISB
            ))

        # 2. Enseignant de démonstration : opt-in explicite et jamais de mot de
        #    passe codé en dur. En production, les comptes E sont créés via
        #    POST /users par le Responsable ou par un provisioning externe.
        if not settings.SEED_DEMO_TEACHER:
            logger.info("Amorçage enseignant de démonstration désactivé (SEED_DEMO_TEACHER=false)")
        else:
            champs_demo = (
                settings.DEMO_TEACHER_EMAIL,
                settings.DEMO_TEACHER_PASSWORD,
                settings.DEMO_TEACHER_NOM,
                settings.DEMO_TEACHER_PRENOM,
            )
            if not all(champs_demo):
                raise ValueError(
                    "SEED_DEMO_TEACHER=true exige DEMO_TEACHER_EMAIL, "
                    "DEMO_TEACHER_PASSWORD, DEMO_TEACHER_NOM et DEMO_TEACHER_PRENOM"
                )
            teacher_email = str(settings.DEMO_TEACHER_EMAIL).strip().lower()
            teacher_user = session.query(Utilisateur).filter_by(email=teacher_email).first()
            if not teacher_user:
                logger.info("Création de l'enseignant de démonstration configuré")
                teacher_user = Utilisateur(
                    nom=str(settings.DEMO_TEACHER_NOM),
                    prenom=str(settings.DEMO_TEACHER_PRENOM),
                    email=teacher_email,
                    motDePasse=get_password_hash(str(settings.DEMO_TEACHER_PASSWORD)),
                    role=RoleEnum.E,
                    is_active=True,
                )
                session.add(teacher_user)
                session.flush()
                session.add(Enseignant(
                    utilisateur_id=teacher_user.id,
                    departement=Departement.Informatique,
                    gradeAcademique=Grade.MaitreAssistant,
                    specialite="Intelligence Artificielle & Génie Logiciel",
                    universite=Universite.IIT,
                ))

        # 3. Aucune formation n'est semée : le catalogue est rempli par
        #    ``make ingest`` à partir des documents officiels crawlés.
        session.commit()
        logger.info("Amorçage terminé (sans catalogue — ingestion officielle requise)")
    except Exception as exc:
        session.rollback()
        logger.error("Échec de l'amorçage", extra={"extra_fields": {"raison": str(exc)}})
        raise
    finally:
        session.close()


if __name__ == "__main__":
    # Exécution directe : python -m app.db.seed
    seed_database()
