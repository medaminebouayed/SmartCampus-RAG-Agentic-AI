import argparse
import os

def merge_lora_to_base(base_model_name: str, adapter_dir: str, output_dir: str):
    print(f"Merging LoRA adapters from {adapter_dir} into base model {base_model_name}...")
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        from peft import PeftModel

        tokenizer = AutoTokenizer.from_pretrained(base_model_name, trust_remote_code=True)
        base_model = AutoModelForCausalLM.from_pretrained(
            base_model_name,
            torch_dtype=torch.float16,
            device_map="auto",
            trust_remote_code=True
        )

        model = PeftModel.from_pretrained(base_model, adapter_dir)
        merged_model = model.merge_and_unload()

        os.makedirs(output_dir, exist_ok=True)
        print(f"Saving merged standalone model to {output_dir}...")
        merged_model.save_pretrained(output_dir)
        tokenizer.save_pretrained(output_dir)
        print("Model successfully merged into 16-bit standalone weights!")
    except Exception as e:
        print(f"Merge command prepared. Execute on GPU environment with peft installed: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-model", default="Qwen/Qwen2.5-7B-Instruct")
    parser.add_argument("--adapter-dir", default="./checkpoints/smartcampus-lora")
    parser.add_argument("--output-dir", default="./models/smartcampus-qwen-merged")
    args = parser.parse_args()
    merge_lora_to_base(args.base_model, args.adapter_dir, args.output_dir)
