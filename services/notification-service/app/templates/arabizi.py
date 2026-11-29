"""Modèles en **arabizi** (`language="arabizi"`) : arabe tunisien translittéré.

L'arabizi utilise les chiffres 3 (ع), 7 (ح), 9 (ق) et les lettres latines.
Il est très utilisé par les visiteurs (V) et les candidats (C) dans le chat
de l'agent ; les e-mails suivent donc le même code linguistique.

Les marqueurs `{{...}}` restent identiques aux deux autres langues : un seul
contexte métier sert aux trois variantes. Aucun rôle « Admin » n'apparaît :
R = Responsable (IIT + ISB), E = Enseignant, C = Candidat, V = Visiteur.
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

Code l'verification SmartCampus mte3ek howa : {{code}}

L'code ymshi f {{expire_minutes}} d9ay9. Ma t3tih l'7ad mch l'ek.

Kan ma talabch had l'code, ktb l'{{support_email}}.

B'salam,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `confirmation` : réception de candidature. Variables : prenom,
# formation, etablissement, reference, support_email
# ----------------------------------------------------------------------
CONFIRMATION = MessageModele(
    sujet="Confirmation mte3 candidature-ek — {{formation}}",
    corps="""3aslema {{prenom}},

9balna candidature-ek l'{{etablissement}} 3la l'formation "{{formation}}".

Reference mte3 dossier-ek : {{reference}}
T9der tchouf l'7al mte3ha f l'espace candidat.

Kan fik sou2al, ktb l'{{support_email}}.

B'salam,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `relance` : relance agentique. Variables : prenom, formation, jour,
# lien, reference, support_email
# ----------------------------------------------------------------------
RELANCE = MessageModele(
    sujet="Dossier-ek SmartCampus : famma chwia mazal",
    corps="""3aslema {{prenom}},

Dossier-ek 3la "{{formation}}" (reference {{reference}}) mazal ma kmelch.

Minn {{jour}}, famma chwia lin ma sguitch : kmel profil-ek, dir l'QCM wlla 7juz rdv m3a un enseignant.

Kmil dossier-ek : {{lien}}

Kan ta7taj l'3awna, ktb l'{{support_email}}.

B'salam,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `rappel_rdv` (alias `rdv`) : rappel de rendez-vous. Variables :
# prenom, date_rdv, heure_rdv, enseignant, lien, reference, support_email
# ----------------------------------------------------------------------
RAPPEL_RDV = MessageModele(
    sujet="Rappel rdv-ek nhar {{date_rdv}}",
    corps="""3aslema {{prenom}},

Nfakkrk b rdv-ek m3a {{enseignant}} nhar {{date_rdv}} f {{heure_rdv}} (reference {{reference}}).

Ma tnsawch t'kked l'7dour wlla tbaddel l'waqt f l'espace-ek : {{lien}}

Kan ma tijich, ktb l'{{support_email}}.

B'salam,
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

F3el 7sabek w dir mot de passe f : {{lien}}

Kan ma kontch tstanna had l'message, a3lem {{support_email}}.

B'salam,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `recommandation` : recommandation issue du RAG. Variables : prenom,
# formation, etablissement, lien, score, support_email
# ----------------------------------------------------------------------
RECOMMANDATION = MessageModele(
    sujet="Famma formation tji lik : {{formation}}",
    corps="""3aslema {{prenom}},

3la 7sab profil-ek w jawab-ek f l'QCM, n9ter7 lik "{{formation}}" f {{etablissement}} (score : {{score}}).

Chouf l'formation : {{lien}}

T7eb titkellem m3a conseiller ? Ktb l'{{support_email}}.

B'salam,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# ----------------------------------------------------------------------
# `refus` : refus courtois. Variables : prenom, formation, motif,
# lien, reference, support_email
# ----------------------------------------------------------------------
REFUS = MessageModele(
    sujet="Khabar 3la candidature-ek — {{formation}}",
    corps="""3aslema {{prenom}},

B3d l'étude mte3 dossier-ek (reference {{reference}}), candidature-ek l' "{{formation}}" ma tqblch. L'sabab : {{motif}}

T9der tchouf formations o5ra mla7ma lik : {{lien}}

Kan t7eb t3awd tchouf dossier-ek, ktb l'{{support_email}}.

B'salam,
Equipe SmartCampus Admissions (IIT w ISB)""",
)

# Registre arabizi : mêmes sept événements que les registres français/derja.
TEMPLATES: dict[str, MessageModele] = {
    "otp": OTP,
    "confirmation": CONFIRMATION,
    "relance": RELANCE,
    "rappel_rdv": RAPPEL_RDV,
    "compte_cree": COMPTE_CREE,
    "recommandation": RECOMMANDATION,
    "refus": REFUS,
}
