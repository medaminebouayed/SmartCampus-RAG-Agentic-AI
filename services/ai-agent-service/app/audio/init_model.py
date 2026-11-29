"""Pré-télécharge le modèle faster-whisper dans le volume partagé.

Exécuté par le service one-shot ``whisper-model-init`` avant ai-agent-service,
afin que la première transcription audio n'attende pas un téléchargement
Hugging Face (aucune transcription simulée en production).
"""

from __future__ import annotations

from faster_whisper import WhisperModel

from app.core.config import settings


def main() -> None:
    WhisperModel(
        settings.WHISPER_MODEL_SIZE,
        device=settings.WHISPER_DEVICE,
        compute_type=settings.WHISPER_COMPUTE_TYPE,
    )
    print("WHISPER_MODEL_READY")


if __name__ == "__main__":
    main()
