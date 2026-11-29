"""Modèles de messages **français** pour le service de notifications.

Chaque entrée associe un objet `MessageModele` (sujet + corps) à l'un des
sept événements métier. Les variables sont écrites avec la syntaxe
`{{nom_variable}}` et sont échappées par le moteur de rendu avant insertion :
aucun HTML/JavaScript injecté dans un e-mail, aucun CRLF dans le sujet.

Les noms de variables sont identiques dans les trois langues afin qu'un
événement puisse être envoyé en français, en derja ou en arabizi sans changer
le contexte fourni par le core-backend ou par l'agent.
"""

from __future__ import annotations

from app.templates.base import MessageModele

# ----------------------------------------------------------------------
# `otp` : code à usage unique envoyé aux visiteurs (V) et candidats (C).
# Variables : code, prenom, expire_minutes, support_email
# ----------------------------------------------------------------------
OTP = MessageModele(
    sujet="Votre code de vérification SmartCampus : {{code}}",
    corps="""Bonjour {{prenom}},

Votre code de vérification SmartCampus est : {{code}}

Ce code expire dans {{expire_minutes}} minutes. Ne le communiquez à personne.

Si vous n'êtes pas à l'origine de cette demande, ignorez ce message ou
écrivez à {{support_email}}.

Cordialement,
L'équipe SmartCampus Admissions (IIT & ISB)""",
)

# ----------------------------------------------------------------------
# `confirmation` : accusé de réception d'une préinscription / candidature.
# Variables : prenom, formation, etablissement, reference, support_email
# ----------------------------------------------------------------------
CONFIRMATION = MessageModele(
    sujet="Confirmation de votre candidature — {{formation}}",
    corps="""Bonjour {{prenom}},

Nous confirmons la réception de votre candidature à {{etablissement}} pour la formation « {{formation}} ».

Votre référence de dossier est : {{reference}}
Vous pouvez suivre son avancement depuis votre espace candidat.

Pour toute question, contactez {{support_email}}.

Cordialement,
L'équipe SmartCampus Admissions (IIT & ISB)""",
)

# ----------------------------------------------------------------------
# `relance` : relance agentique d'un candidat inactif.
# Variables : prenom, formation, jour, lien, reference, support_email
# ----------------------------------------------------------------------
RELANCE = MessageModele(
    sujet="Votre dossier SmartCampus : quelques étapes restantes",
    corps="""Bonjour {{prenom}},

Votre dossier pour la formation « {{formation}} » (référence {{reference}}) n'est pas encore finalisé.

Depuis {{jour}}, plusieurs étapes restent possibles : compléter votre profil, passer le QCM d'orientation ou prendre rendez-vous avec un enseignant.

Reprendre mon dossier : {{lien}}

Besoin d'aide ? Écrivez à {{support_email}}.

Cordialement,
L'équipe SmartCampus Admissions (IIT & ISB)""",
)

# ----------------------------------------------------------------------
# `rappel_rdv` (alias public : `rdv`) : rappel de rendez-vous planifié.
# Variables : prenom, date_rdv, heure_rdv, enseignant, lien, reference, support_email
# ----------------------------------------------------------------------
RAPPEL_RDV = MessageModele(
    sujet="Rappel de votre rendez-vous du {{date_rdv}}",
    corps="""Bonjour {{prenom}},

Nous vous rappelons votre rendez-vous avec {{enseignant}} prévu le {{date_rdv}} à {{heure_rdv}} (référence {{reference}}).

Pensez à confirmer votre présence ou à reprogrammer le créneau depuis votre espace : {{lien}}

En cas d'empêchement, écrivez à {{support_email}}.

Cordialement,
L'équipe SmartCampus Admissions (IIT & ISB)""",
)

# ----------------------------------------------------------------------
# `compte_cree` : notification de création de compte (candidat, enseignant
# ou responsable — jamais de rôle « Admin »).
# Variables : prenom, email, role, lien, support_email
# ----------------------------------------------------------------------
COMPTE_CREE = MessageModele(
    sujet="Votre compte SmartCampus est créé",
    corps="""Bonjour {{prenom}},

Un compte SmartCampus a été créé pour {{email}} avec le profil {{role}}.

Activez votre compte et définissez votre mot de passe depuis : {{lien}}

Si vous n'attendiez pas ce message, signalez-le à {{support_email}}.

Cordialement,
L'équipe SmartCampus Admissions (IIT & ISB)""",
)

# ----------------------------------------------------------------------
# `recommandation` : proposition de formation issue du RAG / de l'agent.
# Variables : prenom, formation, etablissement, lien, score, support_email
# ----------------------------------------------------------------------
RECOMMANDATION = MessageModele(
    sujet="Une formation pourrait vous intéresser : {{formation}}",
    corps="""Bonjour {{prenom}},

D'après votre profil et vos réponses au QCM, nous vous recommandons la formation « {{formation}} » à {{etablissement}} (score de pertinence : {{score}}).

Découvrir la formation : {{lien}}

Pour en discuter avec un conseiller, écrivez à {{support_email}}.

Cordialement,
L'équipe SmartCampus Admissions (IIT & ISB)""",
)

# ----------------------------------------------------------------------
# `refus` : réponse négative, toujours courtoise et orientée solution.
# Variables : prenom, formation, motif, lien, reference, support_email
# ----------------------------------------------------------------------
REFUS = MessageModele(
    sujet="Mise à jour de votre candidature — {{formation}}",
    corps="""Bonjour {{prenom}},

Après étude de votre dossier (référence {{reference}}), votre candidature à la formation « {{formation}} » n'a malheureusement pas été retenue. Motif : {{motif}}

Vous pouvez consulter d'autres formations adaptées à votre profil : {{lien}}

Pour demander une révision, contactez {{support_email}}.

Cordialement,
L'équipe SmartCampus Admissions (IIT & ISB)""",
)

# Registre français : sept événements, aucun rôle administrateur distinct.
TEMPLATES: dict[str, MessageModele] = {
    "otp": OTP,
    "confirmation": CONFIRMATION,
    "relance": RELANCE,
    "rappel_rdv": RAPPEL_RDV,
    "compte_cree": COMPTE_CREE,
    "recommandation": RECOMMANDATION,
    "refus": REFUS,
}
