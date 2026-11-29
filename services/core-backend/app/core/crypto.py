"""Chiffrement symétrique AES-256-GCM des champs personnels sensibles.

Le DOCX (section 6.7) exige le chiffrement au repos des données sensibles.
Nous chiffrons donc CIN, passeport, adresse et téléphone avec une clé AES-256
dérivée de ``ENCRYPTION_KEY`` (SHA-256), en mode GCM authentifié.

Format sérialisé (base64 URL-safe) : ``iv(12) || tag(16) || ciphertext``.
Une valeur déjà chiffrée est détectée par le préfixe ``enc:v1:`` afin de
rendre les opérations idempotentes.
"""

import base64
import hashlib
from typing import Optional

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

PREFIXE = "enc:v1:"
_TAILLE_IV = 12


def _cle() -> bytes:
    """Dérive une clé AES-256 (32 octets) depuis la configuration."""
    return hashlib.sha256(settings.ENCRYPTION_KEY.encode("utf-8")).digest()


def chiffrer(valeur: Optional[str]) -> Optional[str]:
    """Chiffre une chaîne, ou renvoie ``None`` / la valeur déjà chiffrée."""
    if valeur is None:
        return None
    texte = str(valeur)
    if not texte or texte.startswith(PREFIXE):
        return texte
    iv = hashlib.sha256((texte + settings.ENCRYPTION_KEY).encode("utf-8")).digest()[:_TAILLE_IV]
    # AESGCM encapsule le tag d'authentification dans le résultat.
    chiffre = AESGCM(_cle()).encrypt(iv, texte.encode("utf-8"), None)
    brut = iv + chiffre
    return PREFIXE + base64.urlsafe_b64encode(brut).decode("ascii")


def dechiffrer(valeur: Optional[str]) -> Optional[str]:
    """Déchiffre une valeur produite par :func:`chiffrer` (tolérant aux anciennes valeurs)."""
    if valeur is None:
        return None
    texte = str(valeur)
    if not texte.startswith(PREFIXE):
        return texte
    try:
        brut = base64.urlsafe_b64decode(texte[len(PREFIXE):].encode("ascii"))
        iv, chiffre = brut[:_TAILLE_IV], brut[_TAILLE_IV:]
        return AESGCM(_cle()).decrypt(iv, chiffre, None).decode("utf-8")
    except Exception:
        # On ne fait jamais échouer une lecture à cause d'une valeur illisible.
        return "[chiffré illisible]"


def empreinte(valeur: str) -> str:
    """Empreinte SHA-256 utile pour les recherches sans exposer le clair."""
    return hashlib.sha256(valeur.encode("utf-8")).hexdigest()
