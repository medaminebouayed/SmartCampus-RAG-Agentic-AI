"""Générateur de données synthétiques OPTIONNEL / FUTUR.

Règle absolue : ces exemples n'apprennent au modèle QUE :
  1. le style de langue (français, Derja tunisienne, Arabizi) ;
  2. la détection d'intention ;
  3. un comportement de réponse sûr (ne pas inventer, renvoyer vers la source officielle).

Aucun fait officiel (montant, durée, diplôme, programme, particularité d'un
établissement) ne doit être encodé ici. Les valeurs officielles sont toujours
récupérées en direct depuis le backend RAG/core via le catalogue.
"""

import os
import json

# Modèles de dialogues : seule la FORME linguistique et l'intention sont apprises.
# Les réponses contiennent des espaces réservés explicites, jamais de fait officiel.
TUNISIAN_DIALOGUES = [
    {
        "user_fr": "Bonjour, quelles formations puis-je consulter ?",
        "user_tn": "عسلامة، شنوما التكوينات اللي نقدر نلقاهم؟",
        "user_arabizi": "3aslema, chneya les formations li n9der nla9ahom ?",
        "assistant": (
            "3aslema ! Je peux vous aider à explorer le catalogue, mais je ne mémorise aucune liste officielle de formations. "
            "[fait officiel à récupérer via le RAG] — consultez la fiche officielle via le catalogue pour la liste à jour. "
            "Quel domaine vous intéresse ?"
        ),
        "intent": "info_programme",
    },
    {
        "user_fr": "Quel est le montant des frais de scolarité ?",
        "user_tn": "بقداش مصاريف القراية؟",
        "user_arabizi": "b9adeh les frais mte3 l'9raya ?",
        "assistant": (
            "Les montants et les modalités de paiement sont des données officielles : [fait officiel à récupérer via le RAG]. "
            "Je ne dois pas inventer de chiffre ; consultez la fiche officielle via le catalogue pour les montants à jour."
        ),
        "intent": "frais_scolarite",
    },
    {
        "user_fr": "J'hésite entre deux parcours, comment les comparer ?",
        "user_tn": "حاير ما بين زوز مسارات، كيفاش نقرّن؟",
        "user_arabizi": "7ayer bin jouj masar, kifech n9arren ?",
        "assistant": (
            "Je peux vous aider à structurer votre réflexion (intérêts, contraintes, objectifs), mais je ne mémorise pas les caractéristiques officielles des parcours. "
            "[fait officiel à récupérer via le RAG] — consultez la fiche officielle via le catalogue pour chaque formation avant de décider."
        ),
        "intent": "orientation_comparaison",
    },
    {
        "user_fr": "Comment effectuer ma préinscription ?",
        "user_tn": "كيفاش نعمل البري انسكريبسيون متاعي؟",
        "user_arabizi": "kifech na3mel el préinscription mte3i ?",
        "assistant": (
            "La procédure et les pièces demandées sont des informations officielles : [fait officiel à récupérer via le RAG]. "
            "Consultez la fiche officielle via le catalogue ou le portail officiel pour les étapes à jour ; je ne peux pas les inventer."
        ),
        "intent": "preinscription",
    },
    {
        "user_fr": "Y a-t-il des cours du soir ou des aménagements pour les étudiants qui travaillent ?",
        "user_tn": "فما دروس مسائية ولا تسهيلات للناس اللي تخدم؟",
        "user_arabizi": "fama cours de soir wla aménagements lel 3bed li te5dem ?",
        "assistant": (
            "Les horaires et les modalités exacts sont des informations officielles : [fait officiel à récupérer via le RAG]. "
            "Consultez la fiche officielle via le catalogue pour savoir ce qui est réellement proposé."
        ),
        "intent": "modalites_cours",
    },
    {
        "user_fr": "Quelle est la durée des études et quel diplôme est délivré ?",
        "user_tn": "قدش مدة القراية وشنوما الشهادة اللي تعطى؟",
        "user_arabizi": "9adeh mde3 l'9raya w chneya chahada li t3ta ?",
        "assistant": (
            "La durée et le diplôme sont propres à chaque formation officielle : [fait officiel à récupérer via le RAG]. "
            "Je ne mémorise ni durée ni intitulé de diplôme ; consultez la fiche officielle via le catalogue."
        ),
        "intent": "duree_diplome",
    },
]


def generate_synthetic_dataset(output_path: str = "./ml-fine-tuning/dataset_prep/raw_dataset.json"):
    """Écrit les exemples sanitizés (une variante FR, une Derja, une Arabizi par intention)."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    dataset = []

    for item in TUNISIAN_DIALOGUES:
        # Version français
        dataset.append({
            "language": "fr",
            "prompt": item["user_fr"],
            "response": item["assistant"],
            "intent": item["intent"],
        })
        # Version arabe tunisien (Derja)
        dataset.append({
            "language": "tn",
            "prompt": item["user_tn"],
            "response": item["assistant"],
            "intent": item["intent"],
        })
        # Version Arabizi
        dataset.append({
            "language": "arabizi",
            "prompt": item["user_arabizi"],
            "response": item["assistant"],
            "intent": item["intent"],
        })

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(dataset, f, indent=2, ensure_ascii=False)

    print(f"Generated {len(dataset)} synthetic style/intent/safety dialogues -> {output_path}")


if __name__ == "__main__":
    generate_synthetic_dataset()
