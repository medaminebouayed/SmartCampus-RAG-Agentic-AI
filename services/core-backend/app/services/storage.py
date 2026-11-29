"""Stockage objet MinIO (S3) — aucun fichier n'est écrit sur le filesystem.

En production, les documents et les audios sont envoyés dans des buckets
MinIO dédiés. En mode test, un simple dictionnaire en mémoire joue le rôle du
stockage : la suite pytest reste autonome tout en vérifiant les mêmes chemins
de code (clés d'objet, suppression, récupération).
"""

import logging
from typing import Dict, Optional

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableException
from app.core.logging import journaliser

_client = None
_objets_memoire: Dict[str, bytes] = {}
"""Stockage de repli utilisé uniquement quand ``TESTING`` est vrai."""


def _client_minio():
    """Crée (à la demande) le client MinIO et garantit les buckets."""
    global _client
    if _client is not None:
        return _client
    try:
        from minio import Minio

        _client = Minio(
            settings.MINIO_ENDPOINT,
            access_key=settings.MINIO_ROOT_USER,
            secret_key=settings.MINIO_ROOT_PASSWORD,
            secure=settings.MINIO_USE_SSL,
        )
        for bucket in (settings.MINIO_BUCKET_DOCUMENTS, settings.MINIO_BUCKET_AUDIO):
            if not _client.bucket_exists(bucket):
                _client.make_bucket(bucket)
        return _client
    except Exception as exc:  # pragma: no cover - dépend de l'infrastructure
        journaliser(logging.ERROR, "minio_indisponible", raison=str(exc))
        raise ServiceUnavailableException("Stockage d'objets indisponible") from exc


def put_object(bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
    """Dépose un objet et renvoie son URI logique ``minio://bucket/key``."""
    if not settings.storage_enabled:
        _objets_memoire[f"{bucket}/{key}"] = data
        return f"minio://{bucket}/{key}"
    try:
        from io import BytesIO

        _client_minio().put_object(
            bucket, key, BytesIO(data), length=len(data), content_type=content_type
        )
    except ServiceUnavailableException:
        raise
    except Exception as exc:  # pragma: no cover
        journaliser(logging.ERROR, "echec_stockage_minio", key=key, raison=str(exc))
        raise ServiceUnavailableException("Échec du stockage du fichier") from exc
    return f"minio://{bucket}/{key}"


def get_object(bucket: str, key: str) -> Optional[bytes]:
    """Récupère un objet ; ``None`` s'il n'existe pas."""
    if not settings.storage_enabled:
        return _objets_memoire.get(f"{bucket}/{key}")
    try:
        reponse = _client_minio().get_object(bucket, key)
        try:
            return reponse.read()
        finally:
            reponse.close()
            reponse.release_conn()
    except Exception as exc:  # pragma: no cover
        journaliser(logging.WARNING, "objet_minio_introuvable", key=key, raison=str(exc))
        return None


def delete_object(bucket: str, key: str) -> None:
    """Supprime un objet (best-effort ; un objet absent n'est pas une erreur)."""
    if not settings.storage_enabled:
        _objets_memoire.pop(f"{bucket}/{key}", None)
        return
    try:
        _client_minio().remove_object(bucket, key)
    except Exception as exc:  # pragma: no cover
        journaliser(logging.WARNING, "echec_suppression_minio", key=key, raison=str(exc))


def uri_vers_cle(uri: str, bucket: str) -> str:
    """Convertit une URI ``minio://bucket/cle`` en clé d'objet."""
    prefixe = f"minio://{bucket}/"
    return uri[len(prefixe):] if uri.startswith(prefixe) else uri
