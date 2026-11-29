"""
Ultra-fast QLoRA fine-tuning script with Unsloth for Qwen 2.5 7B Instruct.
Run on Linux / Google Colab with GPU: python train/train_unsloth.py --config train/config.yaml
"""
import os
import argparse
import yaml
from datasets import load_dataset

def train(config_path: str):
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    print(f"Loading Unsloth FastLanguageModel for {cfg['model']['base_model_name_or_path']}...")
    try:
        from unsloth import FastLanguageModel
        from trl import SFTTrainer
        from transformers import TrainingArguments

        model, tokenizer = FastLanguageModel.from_pretrained(
            model_name=cfg["model"]["base_model_name_or_path"],
            max_seq_length=cfg["model"]["max_seq_length"],
            dtype=None,
            load_in_4bit=cfg["model"]["load_in_4bit"],
        )

        model = FastLanguageModel.get_peft_model(
            model,
            r=cfg["lora"]["r"],
            target_modules=cfg["lora"]["target_modules"],
            lora_alpha=cfg["lora"]["lora_alpha"],
            lora_dropout=cfg["lora"]["lora_dropout"],
            bias=cfg["lora"]["bias"],
            use_gradient_checkpointing=True,
            random_state=cfg["training"]["seed"],
        )

        # Load dataset
        dataset = load_dataset("json", data_files={
            "train": cfg["training"]["dataset_train_path"],
            "validation": cfg["training"]["dataset_val_path"]
        })

        trainer = SFTTrainer(
            model=model,
            tokenizer=tokenizer,
            train_dataset=dataset["train"],
            eval_dataset=dataset["validation"],
            dataset_text_field="messages",
            max_seq_length=cfg["model"]["max_seq_length"],
            dataset_num_proc=2,
            packing=False,
            args=TrainingArguments(
                per_device_train_batch_size=cfg["training"]["per_device_train_batch_size"],
                gradient_accumulation_steps=cfg["training"]["gradient_accumulation_steps"],
                warmup_ratio=cfg["training"]["warmup_ratio"],
                num_train_epochs=cfg["training"]["num_train_epochs"],
                learning_rate=cfg["training"]["learning_rate"],
                fp16=cfg["training"]["fp16"],
                bf16=cfg["training"]["bf16"],
                logging_steps=cfg["training"]["logging_steps"],
                optim="adamw_8bit",
                weight_decay=cfg["training"]["weight_decay"],
                lr_scheduler_type=cfg["training"]["lr_scheduler_type"],
                seed=cfg["training"]["seed"],
                output_dir=cfg["training"]["output_dir"],
            ),
        )

        print("Starting Unsloth QLoRA Training...")
        trainer.train()

        print(f"Saving LoRA adapters to {cfg['training']['output_dir']}...")
        model.save_pretrained(cfg["training"]["output_dir"])
        tokenizer.save_pretrained(cfg["training"]["output_dir"])
        print("Training successfully completed!")
    except ImportError:
        print("Unsloth not installed. Please install with: pip install unsloth")
        print("Or use train_peft_hf.py for standard Hugging Face training.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="train/config.yaml")
    args = parser.parse_args()
    train(args.config)
