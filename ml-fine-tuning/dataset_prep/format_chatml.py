import os
import json
import random

SYSTEM_PROMPT = (
    "Tu es SmartCampus AI, assistant d'orientation universitaire. "
    "Tu comprends le français, l'arabe tunisien (Derja) et l'Arabizi. "
    "Tu identifies l'intention de la question et tu réponds avec bienveillance dans la langue du candidat. "
    "Tu ne mémorises aucun fait officiel (montant, durée, diplôme, programme, établissement) : "
    "les faits officiels viennent toujours du backend RAG/core en direct — [fait officiel à récupérer via le RAG] — "
    "et tu invites à consulter la fiche officielle via le catalogue."
)

def format_to_chatml(
    input_json_path: str = "./ml-fine-tuning/dataset_prep/raw_dataset.json",
    output_dir: str = "./ml-fine-tuning/data"
):
    if not os.path.exists(input_json_path):
        from generate_synthetic_data import generate_synthetic_dataset
        generate_synthetic_dataset(input_json_path)

    with open(input_json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    os.makedirs(output_dir, exist_ok=True)
    chatml_records = []

    for item in data:
        chatml_records.append({
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": item["prompt"]},
                {"role": "assistant", "content": item["response"]}
            ]
        })

    random.seed(42)
    random.shuffle(chatml_records)

    split_idx = int(len(chatml_records) * 0.85)
    train_data = chatml_records[:split_idx]
    val_data = chatml_records[split_idx:]

    train_path = os.path.join(output_dir, "train.jsonl")
    val_path = os.path.join(output_dir, "val.jsonl")

    with open(train_path, "w", encoding="utf-8") as f:
        for r in train_data:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    with open(val_path, "w", encoding="utf-8") as f:
        for r in val_data:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"ChatML dataset formatted: {len(train_data)} train samples, {len(val_data)} validation samples.")
    print(f"Files saved: {train_path}, {val_path}")

if __name__ == "__main__":
    format_to_chatml()
