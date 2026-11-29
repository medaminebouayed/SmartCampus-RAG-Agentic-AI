"""Contrôles de sécurité des téléversements (DOCX section 6.6).

* type MIME **réel** détecté avec python-magic (jamais l'extension fournie) ;
* taille maximale : 50 Mo pour les documents, 10 Mo pour les audios ;
* durée maximale audio : 2 minutes (lecture de l'en-tête WAV quand disponible) ;
* antivirus ClamAV via le protocole INSTREAM (activable/désactivable) ;
* signature EICAR vérifiée localement en complément.

Les erreurs renvoyées suivent la Table 30 : DOC_001 (415), WHISPER_001 (415),
WHISPER_002 (413) et PAYLOAD_TOO_LARGE (413).
"""

import asyncio
import logging
import struct
from typing import Optional, Tuple

from app.core.config import settings
from app.core.exceptions import (
    AudioFormatException,
    AudioTooLargeException,
    PayloadTooLargeException,
    ServiceUnavailableException,
    VirusDetectedException,
)
from app.core.logging import journaliser

TYPES_DOCUMENTS_AUTORISES = {
    "application/pdf",
    "text/html",
    "text/plain",
    "text/csv",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
EXTENSIONS_AUDIO = {".wav", ".mp3", ".m4a"}
SIGNATURE_EICAR = b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE"


def detect_mime(donnees: bytes, nom_fichier: Optional[str] = None) -> str:
    """Détecte le type MIME réel du contenu (python-magic, repli par signature)."""
    try:
        import magic

        return (magic.from_buffer(donnees[:8192], mime=True) or "").lower()
    except Exception:  # pragma: no cover - bibliothèque optionnelle
        if donnees.startswith(b"%PDF"):
            return "application/pdf"
        if donnees.lstrip()[:5].lower() in (b"<html", b"<!doc"):
            return "text/html"
        return "application/octet-stream"


def verifier_document(donnees: bytes, nom_fichier: str) -> str:
    """Valide taille et MIME d'un document, renvoie le MIME détecté."""
    if len(donnees) > settings.MAX_DOCUMENT_BYTES:
        raise PayloadTooLargeException("Le document dépasse la limite de 50 Mo")
    mime = detect_mime(donnees, nom_fichier)
    if mime not in TYPES_DOCUMENTS_AUTORISES:
        raise VirusDetectedException(
            f"DOC_001 : type MIME non autorisé pour le corpus RAG ({mime})"
        )
    return mime


def duree_wav(donnees: bytes) -> Optional[float]:
    """Extrait la durée d'un fichier WAV à partir de l'en-tête RIFF."""
    if len(donnees) < 44 or donnees[:4] != b"RIFF" or donnees[8:12] != b"WAVE":
        return None
    try:
        position = 12
        byte_rate: Optional[int] = None
        taille_donnees: Optional[int] = None
        while position + 8 <= len(donnees):
            identifiant = donnees[position:position + 4]
            taille_bloc = struct.unpack("<I", donnees[position + 4:position + 8])[0]
            contenu = position + 8
            if identifiant == b"fmt " and contenu + 16 <= len(donnees):
                byte_rate = struct.unpack("<I", donnees[contenu + 8:contenu + 12])[0]
            elif identifiant == b"data":
                taille_donnees = taille_bloc
                break
            position = contenu + taille_bloc + (taille_bloc % 2)
        if byte_rate and taille_donnees is not None:
            return taille_donnees / byte_rate
    except (struct.error, ValueError):
        return None
    return None


def verifier_audio(
    donnees: bytes,
    nom_fichier: str,
    mime_declare: Optional[str] = None,
    duree_declaree: Optional[float] = None,
) -> Tuple[str, Optional[float]]:
    """Valide taille/format/durée d'un vocal, renvoie (MIME, durée)."""
    if len(donnees) > settings.MAX_AUDIO_BYTES:
        raise AudioTooLargeException("WHISPER_002 : audio supérieur à 10 Mo")
    extension = "." + nom_fichier.rsplit(".", 1)[-1].lower() if "." in nom_fichier else ""
    mime = detect_mime(donnees, nom_fichier)
    autorise = mime.startswith("audio/") or (
        extension in EXTENSIONS_AUDIO and mime in ("application/octet-stream", "video/mp4", "")
    )
    if not autorise or (extension and extension not in EXTENSIONS_AUDIO):
        raise AudioFormatException()
    duree = duree_wav(donnees) or duree_declaree
    if duree is not None and duree > settings.MAX_AUDIO_DURATION_SECONDS:
        raise AudioTooLargeException("WHISPER_002 : durée maximale de 2 minutes dépassée")
    return mime, duree


async def scan_antivirus(donnees: bytes) -> None:
    """Scanne un fichier avec ClamAV ; lève DOC_001 si un virus est détecté."""
    if SIGNATURE_EICAR in donnees:
        raise VirusDetectedException("DOC_001 : fichier rejeté par l'analyse antivirus")
    if not settings.clamav_enabled:
        return
    try:
        connexion_reader, connexion_writer = await asyncio.wait_for(
            asyncio.open_connection(settings.CLAMAV_HOST, settings.CLAMAV_PORT), timeout=2.0
        )
        connexion_writer.write(b"zINSTREAM\0")
        for debut in range(0, len(donnees), 8192):
            morceau = donnees[debut:debut + 8192]
            connexion_writer.write(struct.pack("!L", len(morceau)) + morceau)
        connexion_writer.write(struct.pack("!L", 0))
        await connexion_writer.drain()
        reponse = await asyncio.wait_for(connexion_reader.read(4096), timeout=5.0)
        connexion_writer.close()
        texte = reponse.decode("utf-8", errors="replace")
        if "FOUND" in texte:
            raise VirusDetectedException(f"DOC_001 : menace détectée ({texte.strip()})")
        if "OK" not in texte:
            raise ServiceUnavailableException("Réponse ClamAV inattendue")
    except VirusDetectedException:
        raise
    except ServiceUnavailableException:
        if settings.CLAMAV_REQUIRED:
            raise
        journaliser(logging.WARNING, "clamav_ignore_indisponible")
    except Exception as exc:  # pragma: no cover - réseau
        journaliser(logging.WARNING, "clamav_indisponible", raison=str(exc))
        if settings.CLAMAV_REQUIRED:
            raise ServiceUnavailableException("Scan antivirus indisponible") from exc
