"""Modèles en **tunisien / Derja** (`language="tn"` ou `"derja"`).

La derja est la langue de tous les jours des candidats tunisiens : ton
direct, tutoiement, mots empruntés au français. Les marqueurs `{{...}}` sont
strictement les mêmes que dans les modèles français afin que le contexte
métier soit réutilisable sans transformation.

Rappel des rôles : C = Candidat, E = Enseignant, R = Responsable, V = Visiteur.
Aucun modèle ne fait référence à un rôle « Admin » inexistant.
"""

from __future__ import annotations

from app.templates.base import MessageModele

# ----------------------------------------------------------------------
# `otp` : code à usage unique. Variables : code, prenom,
# expire_minutes, support_email
# ----------------------------------------------------------------------
OTP = MessageModele(
    sujet="Code-ek SmartCampus : {{code}}",
    corps="""3aslema {{prenom}},

Code-ek l'vérification SmartCampus howa : {{code}}

L'code yemsi f {{expire_minutes}} dqayeq. Ma t3tih l'7ad mch l'ek.

Kan ma talabch had l'code, a3mel l'bel à {{support_email}}.

Bi l'khater,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `confirmation` : réception de candidature. Variables : prenom,
# formation, etablissement, reference, support_email
# ----------------------------------------------------------------------
CONFIRMATION = MessageModele(
    sujet="T'kkedna candidature-ek — {{formation}}",
    corps="""3aslema {{prenom}},

T'kkedna li candidature-ek waslet l'{{etablissement}} 3la l'formation "{{formation}}".

Référence mte3 dossier-ek : {{reference}}
T9der tchouf wach fiha jdida f l'espace candidat.

Kan fik sual, ktb l'{{support_email}}.

Bi l'khater,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `relance` : relance agentique. Variables : prenom, formation, jour,
# lien, reference, support_email
# ----------------------------------------------------------------------
RELANCE = MessageModele(
    sujet="Dossier-ek SmartCampus : famma chwia mazal",
    corps="""3aslema {{prenom}},

Dossier-ek 3la "{{formation}}" (référence {{reference}}) mazal ma kmelch.

Minn {{jour}}, famma chwia lin masawwich : kmel profil-ek, a3mel l'QCM wllé 7ezzed rdv m3a un enseignant.

Kmd l'dossier-ek : {{lien}}

Kan ta7taj l'3awna, ktb l'{{support_email}}.

Bi l'khater,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `rappel_rdv` (alias `rdv`) : rappel de rendez-vous. Variables :
# prenom, date_rdv, heure_rdv, enseignant, lien, reference, support_email
# ----------------------------------------------------------------------
RAPPEL_RDV = MessageModele(
    sujet="Tdkkar rdv-ek nhar {{date_rdv}}",
    corps="""3aslema {{prenom}},

Nfakkrk b rdv-ek m3a {{enseignant}} nhar {{date_rdv}} f {{heure_rdv}} (référence {{reference}}).

Ma tnsawch t'kked l'7dour wllé tbaddel l'waqt f l'espace-ek : {{lien}}

Kan ma tijich, ktb l'{{support_email}}.

Bi l'khater,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `compte_cree` : création de compte. Variables : prenom, email,
# role, lien, support_email
# ----------------------------------------------------------------------
COMPTE_CREE = MessageModele(
    sujet="7sabek SmartCampus tmma",
    corps="""3aslema {{prenom}},

7sabek SmartCampus tmma l'{{email}} b l'profil {{role}}.

F3el 7sabek w a3mel mot de passe f : {{lien}}

Kan ma kontch tstanna had l'message, a3lem {{support_email}}.

Bi l'khater,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `recommandation` : recommandation RAG / agent. Variables : prenom,
# formation, etablissement, lien, score, support_email
# ----------------------------------------------------------------------
RECOMMANDATION = MessageModele(
    sujet="Famma formation tji lik : {{formation}}",
    corps="""3aslema {{prenom}},

3la 7sab profil-ek w jawab-ek f l'QCM, nns7ouk b "{{formation}}" f {{etablissement}} (score mte3 l'mla7ma : {{score}}).

Chouf l'formation : {{lien}}

T7eb titkellem m3a conseiller ? Ktb l'{{support_email}}.

Bi l'khater,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `refus` : refus courtois. Variables : prenom, formation, motif,
# lien, reference, support_email
# ----------------------------------------------------------------------
REFUS = MessageModele(
    sujet="Khabar 3la candidature-ek — {{formation}}",
    corps="""3aslema {{prenom}},

B3d l'étude mte3 dossier-ek (référence {{reference}}), candidature-ek l' "{{formation}}" ma t'kkedch. L'sabab : {{motif}}

T9der tchouf formations o5ra mla7ma lik : {{lien}}

Kan t7eb t3awd tchouf dossier-ek, ktb l'{{support_email}}.

Bi l'khater,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# Registre derja : mêmes sept événements que le registre français.
TEMPLATES: dict[str, MessageModele] = {
    "otp": OTP,
    "confirmation": CONFIRMATION,
    "relance": RELANCE,
    "rappel_rdv": RAPPEL_RDV,
    "compte_cree": COMPTE_CREE,
    "recommandation": RECOMMANDATION,
    "refus": REFUS,
}
