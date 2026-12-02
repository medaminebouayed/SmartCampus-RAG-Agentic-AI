"""Modèle relationnel complet (aligné sur le diagramme de classes).

Toutes les tables et entités du diagramme sont conservées telles quelles.
Les seules colonnes ajoutées sont celles rendues nécessaires par les contrats
d'API et la conformité RGPD : consentement (IP + horodatage), chiffrement des
champs sensibles, jetons de rafraîchissement hachés, OTP, audit d'accès,
provenance des documents et informations de synthèse QCM/recommandations.

Rôles : exactement ``V`` (visiteur), ``C`` (candidat), ``E`` (enseignant),
``R`` (responsable, périmètre IIT + ISB). Il n'existe aucun autre rôle.
"""

import enum
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Enum as SQLEnum,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.db.base import Base


def utc_now() -> datetime:
    """Retourne l'heure UTC **naïve** pour les colonnes ``DateTime``.

    Toutes les colonnes du schéma sont ``TIMESTAMP WITHOUT TIME ZONE`` :
    fournir un datetime conscient (``tzinfo=UTC``) fait échouer l'INSERT
    sous PostgreSQL/asyncpg avec « can't subtract offset-naive and
    offset-aware datetimes ». On stocke donc l'UTC sans fuseau, comme attendu
    par le schéma ; les conversions en datetime conscient se font à la
    sérialisation si nécessaire.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


# =============================================================================
# ÉNUMÉRATIONS — conservées telles quelles par rapport au diagramme de classes
# =============================================================================


class Sexe(str, enum.Enum):
    """Genre du candidat."""

    Homme = "Homme"
    Femme = "Femme"


class Diplome(str, enum.Enum):
    """Diplômes académiques du diagramme."""

    Baccalaureat = "Baccalauréat"
    Prepa = "Prépa"
    Licence = "Licence"
    Mastere = "Mastere"


class Universite(str, enum.Enum):
    """Deux établissements du périmètre, gérés par le même Responsable."""

    IIT = "IIT"
    ISB = "ISB"


class Cours(str, enum.Enum):
    """Régime de suivi des cours."""

    cours_de_jour = "cours de jour"
    cours_de_soir = "cours de soir"


class Niveau(str, enum.Enum):
    """Niveau d'études du diagramme."""

    Niveau_1 = "1"
    Niveau_2 = "2"
    Niveau_3 = "3"


class TypeTarif(str, enum.Enum):
    """Type de tarif, tel qu'attendu par le contrat d'ingestion."""

    fraisNational = "fraisNational"
    fraisInternational = "frais international"


class Devise(str, enum.Enum):
    """Devise des tarifs."""

    DT = "DT"
    EUR = "€"


class Source(str, enum.Enum):
    """Canal de découverte de l'établissement."""

    ReseauxSociaux = "Réseaux sociaux"
    AmisParents = "Amis/Parents"
    SiteWeb = "Site Web"
    SMS = "SMS"
    Press = "Press"
    Foire = "Foire"
    TourneLycee = "Tourné Lycée"
    Evenement = "Evenement"
    Email = "Email"
    RadioTV = "Radio/TV"
    Autre = "Autre"


class DiplomeSouhaite(str, enum.Enum):
    """Toutes les formations ciblables du catalogue IIT / ISB."""

    L_BA = "Licence in Business Administration(ENG)"
    L_BI = "Licence en Business Intelligence(Bilingue)"
    L_GESTION = "Licence Nationale en Gestion(FR)"
    L_COMPTABILITE = "Licence Nationale en Comptabilité(FR)"
    L_DROIT_PRIVE = "Licence Nationale en Droit Privé(FR)"
    L_DROIT_AFFAIRES = "Licence Nationale en Droit des Affaires(FR)"
    L_ECONOMICS = "Licence en science économique : Business Economics (with AI)(FR)"
    L_TRANSPORT = "Licence en science économique : Transport et Logistique(FR)"
    M_MBA = "Master in Business Administration (MBA)(ENG)"
    M_MARKETING_DIGITAL = "Mastère en Marketing Digital(FR)"
    M_COMPTABILITE = "Master en Comptabilité(FR)"
    M_FINANCE_ENTREPRISE = "Mastère Finance d'Entreprise et Ingénierie Financière(FR)"
    MSC_DIGITAL_MARKETING = "Master of Science (MSc) in Digital Marketing(ENG)"
    MSC_FINANCE = "Master of Science (MSc) in Finance(ENG)"
    M_DROIT = "Master en Droit(FR)"
    CYCLE_PREPARATOIRE = "Cycle Préparatoire"
    L_INFORMATIQUE = "Licence en Informatique : Génie Logiciel et Système d'Information"
    L_GENIE_INDUSTRIEL = "Licence en Génie Industriel : Management des Systèmes Industriels"
    M_INDUSTRIE_4 = "Master Industrie 4.0"
    ING_GENIE_CIVIL = "Génie Civil"
    ING_GENIE_PROCEDES = "Génie des Procédés"
    ING_GENIE_MECANIQUE = "Génie Mécanique"
    ING_GENIE_TELECOM = "Génie des Télécommunications"
    ING_GENIE_INFORMATIQUE = "Génie Informatique"
    ING_GENIE_INDUSTRIEL = "Génie Industriel"
    ARCHITECTURE = "Architecture"


class StatutPreinscription(str, enum.Enum):
    """Décision prise sur une préinscription."""

    accepte = "accepté"
    refuse = "refusé"
    en_attente = "en_attente"


class DossierStatus(str, enum.Enum):
    """Automaton du dossier : transitions validées côté serveur."""

    EXPLORATION = "EXPLORATION"
    PROFIL_ENRICHI = "PROFIL_ENRICHI"
    PREINSCRIT = "PREINSCRIT"
    QCM_FAIT = "QCM_FAIT"
    ENTRETIEN_PLANIFIE = "ENTRETIEN_PLANIFIE"
    ENTRETIEN_REALISE = "ENTRETIEN_REALISE"
    INSCRIT = "INSCRIT"
    ABANDONNE = "ABANDONNE"


class StatutRecommandation(str, enum.Enum):
    """Statuts internes d'une recommandation (DTO : genere/valide/ajuste/refuse)."""

    validee = "validée"
    ajustee = "ajustée"
    a_valider = "à validée"
    refusee = "refusée"


class StatutRDV(str, enum.Enum):
    """Statut d'un rendez-vous du diagramme."""

    confirme = "confirmé"
    reporte = "reporté"
    Annule = "Annulé"


class Avis(str, enum.Enum):
    """Avis de l'enseignant à l'issue de l'entretien."""

    Favorable = "Favorable"
    Defavorable = "Défavorable"


class NiveauQSM(str, enum.Enum):
    """Niveau de difficulté d'une question / d'un QCM."""

    facile = "facile"
    moyenne = "moyenne"
    difficile = "difficile"
    Avance = "Avancé"
    Intermediaire = "Intermédiaire"
    A_considerer = "A considérer"


class Categorie(str, enum.Enum):
    """Catégorie des questions de QCM."""

    Algorithmique = "Algorithmique"
    logiquetMath = "logiquetMath"
    gestionEtEconomie = "gestionEtEconomie"


class Departement(str, enum.Enum):
    """Département d'appartenance d'un enseignant."""

    Civil = "Civil"
    Industriel = "Industriel"
    Informatique = "Informatique"
    Procedes = "Procédés"
    Mecanique = "Mécanique"
    Telecommunications = "Télécommunications"
    ComptabiliteFinance = "Comptabilité et Finance"
    MarketingEBusiness = "Marketing et E-Business"
    GestionSystemesInformation = "Gestion des Systèmes d'Information"
    IngenierieAffaires = "Ingénierie des Affaires"
    GestionRisques = "Gestion des Risques"
    Entreprenariat = "Entreprenariat"
    AdministrationAffaires = "Administration des Affaires (MBA)"


class typeNotif(str, enum.Enum):
    """Type de notification interne."""

    Confirmation = "Confirmation"
    Annonce = "Annonce"


class CategorieDoc(str, enum.Enum):
    """Catégorie d'un document du corpus RAG."""

    Guide = "Guide"
    Formation = "Formation"


class Grade(str, enum.Enum):
    """Grade académique d'un enseignant."""

    MaitreAssistant = "MaitreAssistant"
    Assistant = "Assistant"
    ExpertProfessionnel = "ExpertProfessionnel"
    ProfesseurEnseignementSuperieur = "ProfesseurEnseignementSuperieur"
    MaitreConferences = "MaitreConferences"


class stautDoc(str, enum.Enum):
    """États du traitement d'un document (table DOCX 19)."""

    EnCours = "En cours"
    Termine = "Terminé"
    Erreur = "Erreur"


class TraitementType(str, enum.Enum):
    """Nature d'un traitement documentaire tracé."""

    Ajout = "Ajout"
    Modification = "Modification"
    Suppression = "Suppression"


class satutEntretien(str, enum.Enum):
    """ État d'un entretien."""

    Planifie = "Planifié"
    Termine = "Terminé"


class RoleEnum(str, enum.Enum):
    """Les quatre acteurs autorisés — aucun rôle distinct supplémentaire."""

    V = "V"  # Visiteur : chat anonyme, OTP, préinscription, QCM, RDV
    C = "C"  # Candidat : compte vérifié, son dossier
    E = "E"  # Enseignant : candidats explicitement affectés
    R = "R"  # Responsable : périmètre global IIT + ISB


# =============================================================================
# HIÉRARCHIE DES UTILISATEURS (spécialisation du diagramme de classes)
# =============================================================================


class Utilisateur(Base):
    """Utilisateur authentifiable ; table mère de C/E/R."""

    __tablename__ = "utilisateurs"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    nom = Column(String(100), nullable=False)
    prenom = Column(String(100), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    motDePasse = Column(String(255), nullable=False)  # bcrypt coût 12
    telephone = Column(String(255), nullable=True)  # valeur chiffrée AES-256
    role = Column(SQLEnum(RoleEnum), nullable=False, default=RoleEnum.C)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)
    # RGPD : date d'effacement logique et date d'anonymisation définitive.
    date_effacement = Column(DateTime, nullable=True)
    anonymized_at = Column(DateTime, nullable=True)

    candidat = relationship(
        "Candidat", back_populates="utilisateur", uselist=False,
        cascade="all, delete-orphan", foreign_keys="Candidat.utilisateur_id",
    )
    enseignant = relationship(
        "Enseignant", back_populates="utilisateur", uselist=False,
        cascade="all, delete-orphan", foreign_keys="Enseignant.utilisateur_id",
    )
    responsable = relationship(
        "Responsable", back_populates="utilisateur", uselist=False,
        cascade="all, delete-orphan", foreign_keys="Responsable.utilisateur_id",
    )
    notifications = relationship("Notification", back_populates="utilisateur", cascade="all, delete-orphan")
    refresh_tokens = relationship("RefreshToken", back_populates="utilisateur", cascade="all, delete-orphan")


class Candidat(Base):
    """Dossier candidat (hérite de ``Utilisateur``)."""

    __tablename__ = "candidats"

    id = Column(Integer, primary_key=True, autoincrement=True)
    utilisateur_id = Column(
        Integer, ForeignKey("utilisateurs.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    # Champs sensibles chiffrés au repos (AES-256-GCM).
    CIN = Column(String(255), nullable=True)
    passport = Column(String(255), nullable=True)
    adresse = Column(String(500), nullable=True)
    pays = Column(String(100), nullable=True, default="Tunisie")
    dateNaissance = Column(Date, nullable=True)
    sexe = Column(SQLEnum(Sexe), nullable=True)
    universite = Column(SQLEnum(Universite), nullable=False, default=Universite.IIT)
    statut_dossier = Column(
        SQLEnum(DossierStatus), nullable=False, default=DossierStatus.EXPLORATION
    )
    # Enseignant affecté : référence l'id Utilisateur de l'enseignant.
    enseignant_affecte_id = Column(
        Integer, ForeignKey("utilisateurs.id", ondelete="SET NULL"), nullable=True
    )
    # Consentement RGPD explicite (case à cocher + IP + horodatage).
    consent_ip = Column(String(50), nullable=True)
    consent_at = Column(DateTime, nullable=True)
    consent_version = Column(String(20), nullable=True)
    date_effacement = Column(DateTime, nullable=True)
    anonymized_at = Column(DateTime, nullable=True)

    utilisateur = relationship("Utilisateur", back_populates="candidat", foreign_keys=[utilisateur_id])
    profil = relationship(
        "ProfilCandidat", back_populates="candidat", uselist=False, cascade="all, delete-orphan"
    )
    preinscriptions = relationship("Preinscription", back_populates="candidat", cascade="all, delete-orphan")
    recommandations = relationship("Recommandation", back_populates="candidat", cascade="all, delete-orphan")
    rendez_vous = relationship("RendezVous", back_populates="candidat", cascade="all, delete-orphan")


class ProfilCandidat(Base):
    """Profil académique enrichi (intérêts, matières, objectifs)."""

    __tablename__ = "profils_candidats"

    id = Column(Integer, primary_key=True, autoincrement=True)
    candidat_id = Column(
        Integer, ForeignKey("candidats.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    dernierDiplomeObtenu = Column(SQLEnum(Diplome), nullable=True)
    anneeObtention = Column(String(10), nullable=True)
    diplomeSouhaite = Column(SQLEnum(DiplomeSouhaite), nullable=True)
    niveau = Column(SQLEnum(Niveau), nullable=True)
    cours = Column(SQLEnum(Cours), nullable=True, default=Cours.cours_de_jour)
    sourceConnaissanceUniversite = Column(SQLEnum(Source), nullable=True)
    specialites = Column(JSON, default=list)
    interets = Column(JSON, default=list)
    matieres_preferees = Column(JSON, default=list)
    objectif_professionnel = Column(Text, nullable=True)
    contraintes = Column(Text, nullable=True)

    candidat = relationship("Candidat", back_populates="profil")


class Enseignant(Base):
    """Enseignant (E), responsable d'entretien ou académique."""

    __tablename__ = "enseignants"

    id = Column(Integer, primary_key=True, autoincrement=True)
    utilisateur_id = Column(
        Integer, ForeignKey("utilisateurs.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    departement = Column(SQLEnum(Departement), nullable=False, default=Departement.Informatique)
    gradeAcademique = Column(SQLEnum(Grade), nullable=False, default=Grade.Assistant)
    specialite = Column(String(150), nullable=True)
    universite = Column(SQLEnum(Universite), nullable=False, default=Universite.IIT)

    utilisateur = relationship("Utilisateur", back_populates="enseignant", foreign_keys=[utilisateur_id])
    rendez_vous = relationship("RendezVous", back_populates="enseignant", cascade="all, delete-orphan")


class Responsable(Base):
    """Responsable (R) : unique rôle à périmètre global IIT **et** ISB."""

    __tablename__ = "responsables"

    id = Column(Integer, primary_key=True, autoincrement=True)
    utilisateur_id = Column(
        Integer, ForeignKey("utilisateurs.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    universite = Column(SQLEnum(Universite), nullable=False, default=Universite.IIT)

    utilisateur = relationship("Utilisateur", back_populates="responsable", foreign_keys=[utilisateur_id])


class Visiteur(Base):
    """Session anonyme d'un visiteur (V), identifiée par ``sessionToken``."""

    __tablename__ = "visiteurs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    sessionToken = Column(String(255), unique=True, index=True, nullable=False)
    ip_address = Column(String(50), nullable=True)
    dateVisite = Column(DateTime, default=utc_now)
    email_verifie = Column(String(255), nullable=True)
    converted_candidat_id = Column(
        Integer, ForeignKey("candidats.id", ondelete="SET NULL"), nullable=True
    )

    conversations = relationship("Conversation", back_populates="visiteur")


# =============================================================================
# FORMATIONS, TARIFS, SPÉCIALITÉS, PROGRAMMES (source déterministe RAG)
# =============================================================================


class Formation(Base):
    """Formation académique IIT ou ISB."""

    __tablename__ = "formations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    nom = Column(String(200), nullable=False)
    universite = Column(SQLEnum(Universite), nullable=False, default=Universite.IIT)
    description = Column(Text, nullable=True)
    objectif = Column(Text, nullable=True)
    duree = Column(Integer, default=3)  # durée en années
    debouches = Column(Text, nullable=True)
    conditionsAdmission = Column(Text, nullable=True)
    prerequis = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    tarifs = relationship("Tarif", back_populates="formation", cascade="all, delete-orphan")
    specialites = relationship("Specialite", back_populates="formation", cascade="all, delete-orphan")
    programmes = relationship("ProgrammeEtude", back_populates="formation", cascade="all, delete-orphan")
    equivalences = relationship("Equivalence", back_populates="formation", cascade="all, delete-orphan")


class Tarif(Base):
    """Tarif d'une formation."""

    __tablename__ = "tarifs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    formation_id = Column(Integer, ForeignKey("formations.id", ondelete="CASCADE"), nullable=False)
    montant_9mois = Column(Float, nullable=False)
    type = Column(SQLEnum(TypeTarif), nullable=False, default=TypeTarif.fraisNational)
    annee = Column(String(20), nullable=False, default="2026-2027")
    devise = Column(SQLEnum(Devise), nullable=False, default=Devise.DT)

    formation = relationship("Formation", back_populates="tarifs")


class Specialite(Base):
    """Spécialité rattachée à une formation."""

    __tablename__ = "specialites"

    id = Column(Integer, primary_key=True, autoincrement=True)
    formation_id = Column(Integer, ForeignKey("formations.id", ondelete="CASCADE"), nullable=False)
    nom = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)

    formation = relationship("Formation", back_populates="specialites")


class ProgrammeEtude(Base):
    """Programme d'études (année / semestre)."""

    __tablename__ = "programmes_etudes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    formation_id = Column(Integer, ForeignKey("formations.id", ondelete="CASCADE"), nullable=False)
    nom = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    semestre = Column(Integer, default=1)
    annee = Column(Integer, nullable=True)  # utilisé comme clé par l'ingestion

    formation = relationship("Formation", back_populates="programmes")
    matieres = relationship("Matiere", back_populates="programme", cascade="all, delete-orphan")


class Matiere(Base):
    """Matière d'un programme, avec coefficient et volume horaire."""

    __tablename__ = "matieres"

    id = Column(Integer, primary_key=True, autoincrement=True)
    programme_id = Column(Integer, ForeignKey("programmes_etudes.id", ondelete="CASCADE"), nullable=False)
    nom = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    coefficient = Column(Integer, default=1)
    volumeHoraire = Column(Integer, default=30)

    programme = relationship("ProgrammeEtude", back_populates="matieres")


class Equivalence(Base):
    """Équivalence de diplôme pour l'admission."""

    __tablename__ = "equivalences"

    id = Column(Integer, primary_key=True, autoincrement=True)
    formation_id = Column(Integer, ForeignKey("formations.id", ondelete="CASCADE"), nullable=False)
    description = Column(Text, nullable=True)
    conditions = Column(Text, nullable=True)
    formation_origine = Column(SQLEnum(Diplome), nullable=False)

    formation = relationship("Formation", back_populates="equivalences")


class FAQ(Base):
    """Question/réponse institutionnelle structurée par l'ingestion."""

    __tablename__ = "faqs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    question = Column(Text, nullable=False)
    reponse = Column(Text, nullable=False)
    formation_id = Column(Integer, ForeignKey("formations.id", ondelete="SET NULL"), nullable=True)
    universite = Column(SQLEnum(Universite), nullable=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    formation = relationship("Formation")


# =============================================================================
# ADMISSION, QCM, RECOMMANDATIONS, RENDEZ-VOUS
# =============================================================================


class Preinscription(Base):
    """Préinscription créée après OTP et consentement RGPD."""

    __tablename__ = "preinscriptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    candidat_id = Column(Integer, ForeignKey("candidats.id", ondelete="CASCADE"), nullable=False)
    formation_id = Column(Integer, ForeignKey("formations.id", ondelete="RESTRICT"), nullable=False)
    visiteur_id = Column(Integer, ForeignKey("visiteurs.id", ondelete="SET NULL"), nullable=True)
    dateCreation = Column(DateTime, default=utc_now)
    date_modification = Column(DateTime, default=utc_now, onupdate=utc_now)
    statut = Column(SQLEnum(StatutPreinscription), default=StatutPreinscription.en_attente)
    # Informations déclarées au moment de la préinscription.
    nom = Column(String(100), nullable=True)
    prenom = Column(String(100), nullable=True)
    email = Column(String(255), nullable=True)
    telephone = Column(String(255), nullable=True)
    niveau_etudes = Column(String(50), nullable=True)
    etablissement_vise = Column(String(50), nullable=True)
    interets = Column(JSON, default=list)
    projet_etudes = Column(Text, nullable=True)
    # Consentement explicite : adresse IP + horodatage + version du texte.
    consentement = Column(Boolean, default=False)
    consent_ip = Column(String(50), nullable=True)
    consent_at = Column(DateTime, nullable=True)
    consent_version = Column(String(20), nullable=True)
    # Décision du Responsable / enseignant affecté.
    motif_decision = Column(Text, nullable=True)
    decision_par = Column(Integer, nullable=True)
    decision_at = Column(DateTime, nullable=True)

    candidat = relationship("Candidat", back_populates="preinscriptions")
    formation = relationship("Formation")
    qcm = relationship("QCM", back_populates="preinscription", uselist=False, cascade="all, delete-orphan")


class QCM(Base):
    """QCM adaptatif généré à la fin de la préinscription."""

    __tablename__ = "qcms"

    id = Column(Integer, primary_key=True, autoincrement=True)
    preinscription_id = Column(
        Integer, ForeignKey("preinscriptions.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    candidat_id = Column(Integer, ForeignKey("candidats.id", ondelete="SET NULL"), nullable=True)
    formation_id = Column(Integer, ForeignKey("formations.id", ondelete="SET NULL"), nullable=True)
    score = Column(Float, default=0.0)
    datePassation = Column(DateTime, nullable=True)
    dateCreation = Column(DateTime, default=utc_now)
    niveau = Column(SQLEnum(NiveauQSM), default=NiveauQSM.Intermediaire)
    # Synthèse pédagogique persistée pour l'entretien.
    points_forts = Column(JSON, default=list)
    points_faibles = Column(JSON, default=list)
    recommandations_entretien = Column(Text, nullable=True)

    preinscription = relationship("Preinscription", back_populates="qcm")
    questions = relationship("Question", back_populates="qcm", cascade="all, delete-orphan")


class Question(Base):
    """Question d'un QCM ; la bonne réponse n'est jamais exposée au candidat."""

    __tablename__ = "questions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    qcm_id = Column(Integer, ForeignKey("qcms.id", ondelete="CASCADE"), nullable=False)
    contenu = Column(Text, nullable=False)
    correctReponseId = Column(Integer, nullable=True)
    niveau = Column(SQLEnum(NiveauQSM), default=NiveauQSM.Intermediaire)
    categorie = Column(SQLEnum(Categorie), default=Categorie.Algorithmique)

    qcm = relationship("QCM", back_populates="questions")
    reponses = relationship("Reponse", back_populates="question", cascade="all, delete-orphan")


class Reponse(Base):
    """Proposition de réponse ; ``estCorrecte`` reste côté serveur."""

    __tablename__ = "reponses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    question_id = Column(Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False)
    contenu = Column(Text, nullable=False)
    estSelectionne = Column(Boolean, default=False)
    estCorrecte = Column(Boolean, default=False)

    question = relationship("Question", back_populates="reponses")


class Recommandation(Base):
    """Recommandation de parcours produite par le pipeline agentique."""

    __tablename__ = "recommandations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    candidat_id = Column(Integer, ForeignKey("candidats.id", ondelete="CASCADE"), nullable=False)
    formation_id = Column(Integer, ForeignKey("formations.id", ondelete="CASCADE"), nullable=False)
    nom = Column(String(200), nullable=True)
    scoreCompatibilite = Column(Float, default=0.85)
    justification = Column(Text, nullable=True)
    dateGeneration = Column(DateTime, default=utc_now)
    statut = Column(SQLEnum(StatutRecommandation), default=StatutRecommandation.a_valider)
    # Champs du DTO officiel (table 20).
    avantages = Column(JSON, default=list)
    prerequis = Column(JSON, default=list)
    debouches = Column(JSON, default=list)
    genere_par = Column(String(30), default="systeme")
    valide_par = Column(Integer, nullable=True)
    motif_rejet = Column(Text, nullable=True)

    candidat = relationship("Candidat", back_populates="recommandations")
    formation = relationship("Formation")


class RendezVous(Base):
    """Rendez-vous d'entretien entre un candidat et un enseignant affecté."""

    __tablename__ = "rendez_vous"

    id = Column(Integer, primary_key=True, autoincrement=True)
    candidat_id = Column(Integer, ForeignKey("candidats.id", ondelete="CASCADE"), nullable=False)
    enseignant_id = Column(Integer, ForeignKey("enseignants.id", ondelete="CASCADE"), nullable=False)
    preinscription_id = Column(Integer, ForeignKey("preinscriptions.id", ondelete="SET NULL"), nullable=True)
    dateHeure = Column(DateTime, nullable=False)
    date_proposee = Column(DateTime, nullable=True)
    date_confirmee = Column(DateTime, nullable=True)
    statut = Column(SQLEnum(StatutRDV), default=StatutRDV.confirme)
    salleOuLien = Column(String(255), default="En ligne via Google Meet")
    observations = Column(Text, nullable=True)
    decision_finale = Column(String(50), nullable=True)  # admis / refuse / en_attente / complement_demande
    created_at = Column(DateTime, default=utc_now)

    candidat = relationship("Candidat", back_populates="rendez_vous")
    enseignant = relationship("Enseignant", back_populates="rendez_vous")
    entretien = relationship("Entretien", back_populates="rendez_vous", uselist=False, cascade="all, delete-orphan")


class Entretien(Base):
    """Résultat de l'entretien saisi par l'enseignant affecté."""

    __tablename__ = "entretiens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    rendez_vous_id = Column(
        Integer, ForeignKey("rendez_vous.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    avisEnseignant = Column(SQLEnum(Avis), nullable=True)
    notes = Column(Text, nullable=True)
    orientationFinale = Column(SQLEnum(DiplomeSouhaite), nullable=True)
    statut = Column(SQLEnum(satutEntretien), default=satutEntretien.Planifie)

    rendez_vous = relationship("RendezVous", back_populates="entretien")


# =============================================================================
# CONVERSATIONS, MESSAGES, AUDIO ET MÉMOIRE
# =============================================================================


class Conversation(Base):
    """Conversation texte/audio d'un visiteur ou d'un candidat."""

    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    utilisateur_id = Column(Integer, ForeignKey("utilisateurs.id", ondelete="SET NULL"), nullable=True)
    visiteur_id = Column(Integer, ForeignKey("visiteurs.id", ondelete="SET NULL"), nullable=True)
    # Rattachement au dossier candidat (pour lecture par l'enseignant affecté).
    candidat_id = Column(Integer, ForeignKey("candidats.id", ondelete="SET NULL"), nullable=True)
    session_id = Column(String(100), index=True, nullable=True)
    titre = Column(String(255), default="Nouvelle orientation")
    estFavori = Column(Boolean, default=False)
    language_detected = Column(String(20), default="fr")
    intent_detected = Column(String(50), default="info_programme")
    memory_summary = Column(JSON, default=dict)
    voice_response_enabled = Column(Boolean, default=False)
    dateDernierModification = Column(DateTime, default=utc_now, onupdate=utc_now)
    created_at = Column(DateTime, default=utc_now)

    visiteur = relationship("Visiteur", back_populates="conversations")
    messages = relationship("Message", back_populates="conversation", cascade="all, delete-orphan")


class Message(Base):
    """Message utilisateur/assistant avec sources, métadonnées et audio."""

    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    role = Column(String(20), nullable=False)  # user / assistant / system
    contenu = Column(Text, nullable=False)
    audio_url = Column(String(500), nullable=True)
    audio_key = Column(String(500), nullable=True)  # clé de l'objet MinIO
    audio_duration_seconds = Column(Float, nullable=True)
    tts_audio_key = Column(String(500), nullable=True)  # réponse vocale TTS
    language_detected = Column(String(20), default="fr")
    sources = Column(JSON, default=list)
    metadata_json = Column(JSON, default=dict)  # intent, score, latency_ms, tokens_used, model
    dateEnvoi = Column(DateTime, default=utc_now)

    conversation = relationship("Conversation", back_populates="messages")
    reponse = relationship("ReponseGeneree", back_populates="message", uselist=False, cascade="all, delete-orphan")


class ReponseGeneree(Base):
    """Réponse générée par le LLM et associée à un message."""

    __tablename__ = "reponses_generees"

    id = Column(Integer, primary_key=True, autoincrement=True)
    message_id = Column(
        Integer, ForeignKey("messages.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    contenu = Column(Text, nullable=False)
    date = Column(DateTime, default=utc_now)
    source = Column(String(255), nullable=True)

    message = relationship("Message", back_populates="reponse")


# =============================================================================
# CORPUS DOCUMENTAIRE, VERSIONS, TRAITEMENTS ET SÉCURITÉ
# =============================================================================


class Document(Base):
    """Document du corpus RAG stocké exclusivement dans MinIO."""

    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    nom = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    categorie = Column(SQLEnum(CategorieDoc), default=CategorieDoc.Formation)
    etablissement = Column(SQLEnum(Universite), nullable=False, default=Universite.IIT)
    parcours_id = Column(Integer, ForeignKey("formations.id", ondelete="SET NULL"), nullable=True)
    mime_type = Column(String(100), nullable=False)
    taille_octets = Column(Integer, nullable=False)
    hash_sha256 = Column(String(64), unique=True, index=True, nullable=False)
    status = Column(SQLEnum(stautDoc), default=stautDoc.EnCours)
    chunks_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=utc_now)
    indexed_at = Column(DateTime, nullable=True)
    # Provenance et traçabilité (contrat d'ingestion CONTRACTS.md).
    source_url = Column(Text, nullable=True)
    provenance = Column(String(100), nullable=True)
    document_ref = Column(String(64), index=True, nullable=True)  # identifiant sha256_12chars
    storage_key = Column(String(500), nullable=True)  # clé MinIO, jamais un chemin disque
    uploaded_by = Column(Integer, ForeignKey("utilisateurs.id", ondelete="SET NULL"), nullable=True)
    error_message = Column(Text, nullable=True)

    versions = relationship("VersionDocument", back_populates="document", cascade="all, delete-orphan")
    traitements = relationship("TraitementDocument", back_populates="document", cascade="all, delete-orphan")


class VersionDocument(Base):
    """Version immuable d'un document (chemin logique MinIO)."""

    __tablename__ = "versions_documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    nomFichier = Column(String(255), nullable=False)
    cheminFichier = Column(String(500), nullable=False)
    taille = Column(Float, nullable=False)
    dateAjout = Column(DateTime, default=utc_now)

    document = relationship("Document", back_populates="versions")


class TraitementDocument(Base):
    """Traitement appliqué à un document (ajout, modification, suppression)."""

    __tablename__ = "traitements_documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    typeTraitement = Column(SQLEnum(TraitementType), default=TraitementType.Ajout)
    date = Column(DateTime, default=utc_now)
    statut = Column(SQLEnum(stautDoc), default=stautDoc.EnCours)

    document = relationship("Document", back_populates="traitements")


# =============================================================================
# NOTIFICATIONS, SÉCURITÉ ET AUDIT
# =============================================================================


class Notification(Base):
    """Notification interne d'un utilisateur."""

    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, autoincrement=True)
    utilisateur_id = Column(Integer, ForeignKey("utilisateurs.id", ondelete="CASCADE"), nullable=False)
    type = Column(SQLEnum(typeNotif), default=typeNotif.Confirmation)
    contenu = Column(Text, nullable=False)
    dateEnvoi = Column(DateTime, default=utc_now)
    envoyee = Column(Boolean, default=True)
    estLue = Column(Boolean, default=False)

    utilisateur = relationship("Utilisateur", back_populates="notifications")


class RefreshToken(Base):
    """Refresh token rotatif : seule l'empreinte bcrypt est stockée."""

    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    utilisateur_id = Column(Integer, ForeignKey("utilisateurs.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(255), nullable=False)  # bcrypt coût 12
    lookup_hash = Column(String(64), unique=True, index=True, nullable=False)  # SHA-256 de recherche
    expires_at = Column(DateTime, nullable=False)
    revoked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now)

    utilisateur = relationship("Utilisateur", back_populates="refresh_tokens")


class OTPChallenge(Base):
    """Code OTP à usage unique, stocké sous forme hachée."""

    __tablename__ = "otp_challenges"

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(255), index=True, nullable=False)
    code_hash = Column(String(255), nullable=False)
    session_token = Column(String(255), nullable=True)
    expires_at = Column(DateTime, nullable=False)
    tentatives = Column(Integer, default=0)
    consomme = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utc_now)


class AuditLog(Base):
    """Journal d'accès aux données personnelles et d'actions sensibles."""

    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    acteur_role = Column(String(1), nullable=False)
    acteur_utilisateur_id = Column(Integer, nullable=True)
    action = Column(String(100), nullable=False)
    cible_type = Column(String(100), nullable=True)
    cible_id = Column(String(100), nullable=True)
    ip = Column(String(50), nullable=True)
    user_agent = Column(String(500), nullable=True)
    request_id = Column(String(100), nullable=True)
    detail = Column(JSON, default=dict)
    created_at = Column(DateTime, default=utc_now, index=True)
