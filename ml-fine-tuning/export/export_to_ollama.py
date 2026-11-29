import argparse
import os

MODELFILE_TEMPLATE = """# Modelfile for SmartCampus AI Qwen 2.5
FROM {gguf_path}

# System Prompt
SYSTEM \"\"\"Tu es SmartCampus AI, assistant d'orientation universitaire. Tu comprends le français, le dialecte tunisien (Derja) et l'Arabizi. Tu identifies l'intention et tu réponds avec bienveillance, sans mémoriser aucun fait officiel : les montants, durées, diplômes et programmes viennent toujours du backend RAG/core en direct ; renvoie vers la fiche officielle via le catalogue.\"\"\"

# Hyperparameters
PARAMETER temperature 0.2
PARAMETER top_p 0.9
PARAMETER stop "<|im_end|>"
PARAMETER stop "<|endoftext|>"

TEMPLATE \"\"\"<|im_start|>system
{{{{ .System }}}}<|im_end|>
<|im_start|>user
{{{{ .Prompt }}}}<|im_end|>
<|im_start|>assistant
{{{{ .Response }}}}<|im_end|>\"\"\"
"""

def generate_ollama_modelfile(model_dir: str = "./models/smartcampus-qwen-merged", output_modelfile: str = "Modelfile"):
    gguf_target = os.path.join(model_dir, "smartcampus-qwen-q4_k_m.gguf")
    content = MODELFILE_TEMPLATE.format(gguf_path=gguf_target)

    with open(output_modelfile, "w", encoding="utf-8") as f:
        f.write(content)

    print(f"Generated Ollama Modelfile: {output_modelfile}")
    print("\nTo build and run in Ollama, execute:")
    print(f"  ollama create smartcampus-qwen -f {output_modelfile}")
    print("  ollama run smartcampus-qwen")

if __name__ == "__main__":
    generate_ollama_modelfile()
