"""
Services audio : Speech-to-Text (STT) et Text-to-Speech (TTS).

Contraintes produit / sécurité :
- STT : fichiers <= 10 Mo, durée <= 2 minutes, MIME type contrôlé.
- Post-transcription : normalisation dialectale (Arabizi/Derja) via DialectDetector.
- TTS : provider configurable ; en cas d'échec, lever une erreur explicite (jamais
  d'audio vide en succès déguisé).

Implémentation volontairement robuste aux environnements sans dépendances lourdes :
si faster-whisper/gTTS ne sont pas installés, le service retourne une erreur explicite
sans crasher l'API.
"""

from __future__ import annotations

import io
import logging
import os
import tempfile
from dataclasses import dataclass
from typing import Optional, Tuple

from app.core.config import settings
from app.nlp.dialect_detector import DialectDetector

logger = logging.getLogger("smartcampus.audio")


class AudioValidationError(ValueError):
    """Erreur de validation fichier audio."""


@dataclass
class TranscriptionResult:
    """Résultat normalisé de transcription STT."""

    text: str
    language: str
    confidence: float
    normalized_text: str
    duration_seconds: Optional[float] = None
    provider: str = "faster-whisper"


@dataclass
class SynthesisResult:
    """Résultat normalisé de synthèse vocale TTS."""

    audio_bytes: bytes
    media_type: str
    provider: str
    error: Optional[str] = None


class WhisperSTTService:
    """Service STT basé sur faster-whisper avec lazy loading."""

    def __init__(self) -> None:
        self._model = None
        self._model_load_error: Optional[str] = None

    def _load_model(self):
        """Charge faster-whisper à la demande."""
        if self._model is not None or self._model_load_error is not None:
            return
        try:
            from faster_whisper import WhisperModel  # type: ignore

            self._model = WhisperModel(
                settings.WHISPER_MODEL_SIZE,
                device=settings.WHISPER_DEVICE,
                compute_type=settings.WHISPER_COMPUTE_TYPE,
            )
            logger.info(
                "faster-whisper loaded (size=%s, device=%s)",
                settings.WHISPER_MODEL_SIZE,
                settings.WHISPER_DEVICE,
            )
        except Exception as exc:  # pragma: no cover - dépend de l'env
            self._model_load_error = str(exc)
            logger.warning("faster-whisper unavailable: %s", exc)

    def validate_audio(self, *, filename: str, content_type: Optional[str], size_bytes: int) -> None:
        """Valide les contraintes de sécurité/taille/MIME."""
        if size_bytes <= 0:
            raise AudioValidationError("Fichier audio vide.")
        if size_bytes > settings.MAX_AUDIO_BYTES:
            raise AudioValidationError(
                f"Fichier trop volumineux ({size_bytes} bytes). Limite: {settings.MAX_AUDIO_BYTES} bytes (10 Mo)."
            )
        allowed = settings.allowed_audio_mime_types
        ctype = (content_type or "").lower().split(";")[0].strip()
        if ctype and ctype not in allowed:
            raise AudioValidationError(
                f"Type MIME non supporté: {ctype}. Autorisés: {', '.join(sorted(allowed))}."
            )
        # Vérification extension légère (défense en profondeur).
        ext = os.path.splitext(filename or "")[1].lower()
        if ext and ext not in {".wav", ".mp3", ".webm", ".ogg", ".m4a", ".mp4"}:
            raise AudioValidationError(f"Extension audio non supportée: {ext}")

    def transcribe(self, audio_bytes: bytes, filename: str = "audio.wav", content_type: Optional[str] = None) -> TranscriptionResult:
        """
        Transcrit un audio en texte + détecte la langue.

        Retourne toujours un objet `TranscriptionResult`. En cas d'indisponibilité
        du modèle, lève RuntimeError avec message clair (géré par l'API).
        """
        self.validate_audio(filename=filename, content_type=content_type, size_bytes=len(audio_bytes))
        self._load_model()
        if self._model is None:
            raise RuntimeError(
                f"STT indisponible (faster-whisper non chargé): {self._model_load_error or 'dépendance manquante'}"
            )

        suffix = os.path.splitext(filename or "")[1] or ".wav"
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(audio_bytes)
                tmp_path = tmp.name

            segments, info = self._model.transcribe(tmp_path, beam_size=1, vad_filter=True)
            text_parts = []
            duration = getattr(info, "duration", None)
            for seg in segments:
                # Contrôle durée max (si info.duration absent, estimation via segments).
                seg_end = getattr(seg, "end", None)
                if seg_end and seg_end > settings.MAX_AUDIO_SECONDS:
                    raise AudioValidationError(
                        f"Audio trop long (> {int(settings.MAX_AUDIO_SECONDS)}s). Limite: 2 minutes."
                    )
                text_parts.append(getattr(seg, "text", "").strip())
            if duration and duration > settings.MAX_AUDIO_SECONDS:
                raise AudioValidationError(
                    f"Audio trop long ({duration:.1f}s). Limite: 2 minutes."
                )

            text = " ".join([t for t in text_parts if t]).strip()
            raw_lang = (getattr(info, "language", None) or "fr").lower()
            # faster-whisper retourne des codes ISO; on mappe vers nos langues supportées.
            detected_lang = self._map_language(raw_lang, text)
            # Normalisation dialectale post-transcription (requis).
            normalized_text = DialectDetector.normalize(text)
            if detected_lang in {"tn", "arabizi"}:
                normalized_text = DialectDetector.normalize_for_rag(text)
            lang_conf = float(getattr(info, "language_probability", 0.0) or 0.0)
            return TranscriptionResult(
                text=text,
                language=detected_lang,
                confidence=round(lang_conf, 4),
                normalized_text=normalized_text,
                duration_seconds=float(duration) if duration else None,
                provider="faster-whisper",
            )
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    @staticmethod
    def _map_language(iso_lang: str, text: str) -> str:
        """Mappe la langue STT vers fr/tn/arabizi avec heuristique dialectale."""
        if iso_lang in {"ar", "fa", "ur"}:
            # Script arabe ou dialecte : on affine avec détecteur.
            det = DialectDetector.detect(text)
            return det.language if det.language in {"tn", "arabizi"} else "tn"
        if iso_lang in {"fr", "en"}:
            det = DialectDetector.detect(text)
            # Si l'utilisateur parle Arabizi latin, respecter la détection dialectale.
            if det.language == "arabizi" and det.confidence >= 0.6:
                return "arabizi"
            return "fr"
        det = DialectDetector.detect(text)
        return det.language


class TTSError(RuntimeError):
    """Erreur explicite de synthèse vocale."""

    def __init__(self, *, code: str, message: str, details: Optional[dict] = None, status_code: int = 503) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
        self.status_code = status_code


class TTSService:
    """Service TTS configurable avec erreurs explicites."""

    @staticmethod
    def synthesize(text: str, lang: str = "fr", provider: Optional[str] = None) -> SynthesisResult:
        """
        Synthétise du texte en audio.

        En cas d'échec, lève `TTSError` avec un code stable. Aucun audio vide n'est
        retourné en succès déguisé.
        """
        chosen = (provider or settings.TTS_PROVIDER or "gtts").lower().strip()
        clean_text = (text or "").strip()
        if not clean_text:
            raise TTSError(
                code="AUDIO_TTS_INVALID_INPUT",
                message="Texte vide pour synthèse vocale.",
                details={"provider": chosen},
                status_code=400,
            )

        if chosen in {"none", "disabled"}:
            raise TTSError(
                code="AUDIO_TTS_DISABLED",
                message="TTS désactivé par configuration.",
                details={"provider": chosen},
                status_code=503,
            )

        if chosen == "gtts":
            try:
                from gtts import gTTS  # type: ignore

                tts_lang = "ar" if lang in {"tn", "arabizi"} else "fr"
                tts = gTTS(text=clean_text, lang=tts_lang)
                buf = io.BytesIO()
                tts.write_to_fp(buf)
                audio_bytes = buf.getvalue()
                if not audio_bytes:
                    raise TTSError(
                        code="AUDIO_TTS_EMPTY_OUTPUT",
                        message="Le provider TTS a retourné un audio vide.",
                        details={"provider": "gtts"},
                        status_code=502,
                    )
                return SynthesisResult(audio_bytes, "audio/mpeg", "gtts", error=None)
            except TTSError:
                raise
            except Exception as exc:  # pragma: no cover - dépend réseau/lib
                logger.warning("TTS gTTS failed: %s", exc)
                raise TTSError(
                    code="AUDIO_TTS_UNAVAILABLE",
                    message="Service TTS indisponible.",
                    details={"provider": "gtts", "error": str(exc)},
                    status_code=503,
                ) from exc

        raise TTSError(
            code="AUDIO_TTS_PROVIDER_UNKNOWN",
            message=f"Provider TTS inconnu: {chosen}",
            details={"provider": chosen},
            status_code=400,
        )
