# SmartCampus AI — Fine-Tuning Pipeline for Qwen 2.5 7B Instruct

> ## ⚠️ DOSSIER OPTIONNEL / FUTUR — NON UTILISÉ PAR LA PLATEFORME LIVRÉE
>
> **Ce dossier est OPTIONNEL et expérimental. Il n'est PAS utilisé par la plateforme SmartCampus livrée.**
> La plateforme livrée utilise le modèle servi par **Ollama** (`qwen2.5:7b-instruct`) avec le backend **RAG/core** pour toute donnée officielle.
>
> **Interdiction formelle : aucun fait officiel ni chiffre ne doit être mémorisé** (montant, durée, diplôme, programme, nom ou particularité d'un établissement).
> Tout fait officiel doit provenir du **RAG / backend core en direct** (`[fait officiel à récupérer via le RAG]`), jamais des exemples d'entraînement.
> Les exemples synthétiques n'apprennent que : le style de langue (FR / Derja / Arabizi), la détection d'intention et un comportement de réponse sûr (renvoi vers la fiche officielle via le catalogue au lieu d'inventer).

Ce dossier contient l'ensemble des scripts prêts à l'exécution pour fine-tuner le modèle **Qwen 2.5:7B-Instruct** sur :
1. La compréhension du dialecte tunisien (Derja) et de l'**Arabizi**.
2. La détection d'intentions d'orientation et la formulation de réponses sûres qui renvoient aux fiches officielles via le RAG (sans mémorisation de faits).
3. La génération structurée de réponses conversationnelles respectant le ton académique.

> **Note :** En production actuelle, l'application utilise directement le modèle servi par **Ollama** (`qwen2.5:7b-instruct`). Ces scripts vous permettent d'exécuter l'entraînement lorsque vous disposez d'un GPU dédié (ex: Google Colab A100 / T4, RunPod, serveur local avec 16 Go+ VRAM).

---

## Guide d'Exécution en 5 Étapes

### 1. Préparation du Jeu de Données
Générer les dialogues synthétiques multilingues (FR, TN, Arabizi) et les formater au standard **ChatML** :
```bash
python dataset_prep/generate_synthetic_data.py
python dataset_prep/format_chatml.py
```
Cela produit `data/train.jsonl` et `data/val.jsonl`.

---

### 2. Entraînement QLoRA (Unsloth ou Hugging Face)

#### Option A (Recommandée — 2x plus rapide, 70% moins de VRAM) :
```bash
python train/train_unsloth.py --config train/config.yaml
```

#### Option B (Standard Hugging Face TRL / PEFT) :
```bash
python train/train_peft_hf.py --config train/config.yaml
```

Les adaptateurs LoRA sont sauvegardés dans `./checkpoints/smartcampus-lora/`.

---

### 3. Évaluation Quantitative des Performances
Calculer les métriques BLEU, ROUGE-L et la précision de compréhension d'intentions :
```bash
python evaluate/evaluate_bleu_rouge.py --test-data data/val.jsonl --adapter-dir checkpoints/smartcampus-lora/
python evaluate/evaluate_intent_accuracy.py
```

---

### 4. Fusion des Poids LoRA
Fusionner les adaptateurs LoRA dans le modèle de base 16-bit :
```bash
python export/merge_lora.py --base-model Qwen/Qwen2.5-7B-Instruct --adapter-dir checkpoints/smartcampus-lora/ --output-dir models/smartcampus-qwen-merged/
```

---

### 5. Export vers Ollama
Générer le `Modelfile` et enregistrer le modèle dans Ollama :
```bash
python export/export_to_ollama.py --model-dir models/smartcampus-qwen-merged/
ollama create smartcampus-qwen -f Modelfile
```
Vous pouvez ensuite tester le modèle en local :
```bash
ollama run smartcampus-qwen "3aslema, n7eb na9ra génie informatique fi l'IIT b9adeh el tarif ?"
```
