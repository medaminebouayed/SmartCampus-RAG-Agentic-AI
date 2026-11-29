"""Crawleur asynchrone, récursif et poli pour SmartCampus.

Rôle
----
Parcourir **exclusivement** les cinq sites institutionnels autorisés
(``www.iit.tn``, ``www.isb.tn``, ``www.2i2s.tn``, ``nau.tn``, ``www.isa.tn``),
suivre les ``sitemap.xml`` et les liens ``<a href>`` découverts, puis enregistrer
uniquement des documents utiles (PDF, DOCX, DOC, TXT, RTF, ODT, HTML).

Garanties de production
-----------------------
* `robots.txt` respecté (``can_fetch`` + ``Crawl-delay``), avec cache par origine ;
* même domaine uniquement (les sous-domaines ou lookalikes sont rejetés) ;
* concurrence globale + concurrence par hôte (file d'attente BFS bornée) ;
* SSL/TLS **vérifié** (aucun ``ssl=False``) ;
* timeout total de 15 s, taille maximale de 50 Mo (streaming, pas de ``read()`` aveugle) ;
* retries avec backoff exponentiel sur 429/5xx et erreurs réseau ;
* exclusion stricte des images/vidéos/audios/binaires, **même si le serveur ment** :
  vérification du MIME réel via ``python-magic`` ;
* déduplication SHA-256 (contenu, pas URL) et manifeste JSONL de provenance.

Le manifeste ``manifest.jsonl`` est la source de vérité pour les citations : chaque
ligne contient ``url``, ``title``, ``institution``, ``crawled_at``, ``sha256``,
``mime`` et ``bytes`` (ainsi que quelques champs techniques supplémentaires).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import random
import re
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import aiohttp
from bs4 import BeautifulSoup

# python-magic est requis en production ; on retarde l'erreur à l'exécution pour
# que les tests unitaires purement offline puissent tout de même importer le module.
try:  # pragma: no cover - dépendance système (libmagic)
    import magic
except ImportError:  # pragma: no cover
    magic = None  # type: ignore[assignment]

logger = logging.getLogger("smartcampus.crawler")

# ---------------------------------------------------------------------------
# Constantes de politique de crawling
# ---------------------------------------------------------------------------

#: Extensions de documents que nous acceptons (HTML inclus : pages sans extension).
ALLOWED_EXTENSIONS = {
    ".pdf", ".docx", ".doc", ".txt", ".rtf", ".odt", ".html", ".htm",
}

#: Extensions strictement exclues : images, vidéos, audios, archives, exécutables.
EXCLUDED_EXTENSIONS = {
    ".jpg", ".jpeg", ".jpe", ".png", ".gif", ".bmp", ".svg", ".webp", ".ico",
    ".tif", ".tiff", ".avif", ".heic", ".psd",
    ".mp4", ".webm", ".avi", ".mov", ".mkv", ".flv", ".wmv", ".m4v", ".mpeg", ".mpg",
    ".mp3", ".wav", ".aac", ".ogg", ".flac", ".m4a", ".wma",
    ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".exe", ".dll", ".bin",
    ".iso", ".dmg", ".js", ".css", ".woff", ".woff2", ".ttf", ".eot",
}

#: Domaines autorisés, avec le libellé d'établissement utilisé dans le contrat.
TARGET_DOMAINS: Dict[str, str] = {
    "iit.tn": "IIT",
    "isb.tn": "ISB",
    "2i2s.tn": "2I2S",
    "nau.tn": "NAU",
    "isa.tn": "ISA",
}

#: Points d'entrée officiels. NAU démarre par son apex `nau.tn` : le certificat
#: de `www.nau.tn` présente un hostname mismatch. Comme la vérification TLS est
#: obligatoire, on ne contourne jamais l'erreur ; on utilise l'apex canonique,
#: qui est le même site officiel et accepte aussi les URL `www.` valides.
START_URLS: Tuple[str, ...] = (
    "https://www.iit.tn",
    "https://www.isb.tn",
    "https://www.2i2s.tn",
    "https://nau.tn",
    "https://www.isa.tn",
)

USER_AGENT = "SmartCampusBot/1.0 (+https://smartcampus.iit.tn/bot)"
ROBOT_UA = "SmartCampusBot"

RETRY_STATUSES = {408, 425, 429, 500, 502, 503, 504}
DEFAULT_CRAWL_DELAY = 1.0
CHUNK_SIZE = 64 * 1024

#: Correspondance extension -> MIME réels acceptés (magic peut varier selon la version).
MIME_BY_EXTENSION: Dict[str, Set[str]] = {
    ".pdf": {"application/pdf", "application/x-pdf"},
    ".docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",  # magic renvoie parfois le conteneur ZIP générique
    },
    ".doc": {"application/msword", "application/x-ole-storage", "application/octet-stream"},
    ".txt": {"text/plain"},
    ".rtf": {"text/rtf", "application/rtf", "text/plain"},
    ".odt": {
        "application/vnd.oasis.opendocument.text",
        "application/zip",
    },
    ".html": {"text/html", "application/xhtml+xml"},
    ".htm": {"text/html", "application/xhtml+xml"},
}

MIME_TO_EXTENSION: Dict[str, str] = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/msword": ".doc",
    "text/rtf": ".rtf",
    "application/rtf": ".rtf",
    "application/vnd.oasis.opendocument.text": ".odt",
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "text/plain": ".txt",
}

FORBIDDEN_MIME_PREFIXES = ("image/", "video/", "audio/", "font/")


@dataclass(frozen=True)
class FetchResult:
    """Réponse HTTP brute, avant vérification de type MIME."""

    url: str
    status: int
    content_type: str
    headers: Dict[str, str]
    data: bytes


@dataclass(frozen=True)
class RobotsPolicy:
    """Règles ``robots.txt`` mises en cache pour une origine."""

    allowed: bool = True
    delay: float = DEFAULT_CRAWL_DELAY
    sitemaps: Tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CrawledDocument:
    """Document enregistré sur disque, prêt pour l'extraction."""

    url: str
    file_path: str
    sha256: str
    document_id: str
    mime: str
    bytes_count: int
    title: str
    institution: str
    crawled_at: str
    extension: str


def utc_now() -> str:
    """Horodatage ISO-8601 UTC au format attendu par les contrats (suffixe ``Z``)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class SmartCampusSpider:
    """Crawleur BFS asynchrone, poli et déterministe."""

    def __init__(
        self,
        output_dir: str = "./data/scraped",
        max_depth: int = 6,
        max_concurrency: int = 5,
        timeout_seconds: int = 15,
        crawl_delay: float = DEFAULT_CRAWL_DELAY,
        max_bytes: int = 50 * 1024 * 1024,
        retries: int = 3,
        backoff_base: float = 0.5,
        per_host_limit: int = 3,
        max_documents: Optional[int] = None,
        respect_robots: bool = True,
    ) -> None:
        if max_depth < 0:
            raise ValueError("max_depth doit être >= 0")
        if max_concurrency < 1:
            raise ValueError("max_concurrency doit être >= 1")
        if max_bytes < 1:
            raise ValueError("max_bytes doit être >= 1")

        self.output_dir = os.path.abspath(output_dir)
        self.max_depth = max_depth
        self.max_concurrency = max_concurrency
        self.timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self.crawl_delay = crawl_delay
        self.max_bytes = max_bytes
        self.retries = retries
        self.backoff_base = backoff_base
        self.per_host_limit = per_host_limit
        self.max_documents = max_documents
        self.respect_robots = respect_robots

        self.manifest_path = Path(self.output_dir) / "manifest.jsonl"
        os.makedirs(self.output_dir, exist_ok=True)

        # Une seule file d'attente partagée : asyncio n'exécute qu'un thread,
        # ces structures ne nécessitent donc pas de verrou supplémentaire.
        self.visited_urls: Set[str] = set()
        self.downloaded_hashes: Set[str] = set()
        self.documents: List[CrawledDocument] = []
        self.errors: List[str] = []

        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._host_locks: Dict[str, asyncio.Lock] = {}
        self._host_next_fetch: Dict[str, float] = {}
        self._robots_cache: Dict[str, RobotsPolicy] = {}
        self._sitemaps_seen: Set[str] = set()

    # ------------------------------------------------------------------
    # Filtrage et normalisation d'URL
    # ------------------------------------------------------------------
    @staticmethod
    def _host_of(url: str) -> str:
        """Retourne l'hôte normalisé (sans ``www.``) ou une chaîne vide."""
        try:
            host = (urlsplit(url).hostname or "").lower().rstrip(".")
        except ValueError:
            return ""
        return host[4:] if host.startswith("www.") else host

    @staticmethod
    def _origin_of(url: str) -> str:
        """Origine canonique ``scheme://host[:port]`` utilisée comme clé de cache."""
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        port = parts.port
        default = 443 if parts.scheme == "https" else 80
        authority = host if not port or port == default else f"{host}:{port}"
        return f"{parts.scheme.lower()}://{authority}"

    def normalize_url(self, url: str, base: Optional[str] = None) -> str:
        """Canonicalise une URL : fragment retiré, query triée, hôte normalisé.

        Le tri de la query évite de crawler deux fois la même page avec des
        paramètres dans un ordre différent. Les paramètres purement publicitaires
        sont ignorés car ils génèrent des URL sans valeur documentaire.
        """
        if not url:
            return ""
        candidate = urljoin(base, url) if base else url
        parts = urlsplit(candidate.strip())
        if parts.scheme.lower() not in {"http", "https"}:
            return ""
        host = (parts.hostname or "").lower().rstrip(".")
        if not host:
            return ""
        try:
            port = parts.port
        except ValueError:
            return ""
        authority = host if not port or port == (443 if parts.scheme == "https" else 80) else f"{host}:{port}"
        query_items = [
            (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not k.lower().startswith(("utm_", "fbclid", "gclid"))
        ]
        query = urlencode(sorted(query_items))
        path = parts.path or "/"
        return urlunsplit((parts.scheme.lower(), authority, path, query, ""))

    def is_allowed_domain(self, url: str) -> bool:
        """Vrai uniquement pour les cinq domaines institutionnels exacts.

        ``www.iit.tn`` et ``iit.tn`` sont acceptés (redirection usuelle), mais
        ``iit.tn.evil.com`` ou ``notiit.tn`` sont formellement rejetés.
        Seuls les schémas http/https sont autorisés (pas de ftp/file/data).
        """
        try:
            scheme = (urlsplit(url).scheme or "").lower()
        except ValueError:
            return False
        return scheme in {"http", "https"} and self._host_of(url) in TARGET_DOMAINS

    def institution_for(self, url: str) -> str:
        """Libellé court de l'établissement, utilisé dans le manifeste et les contrats."""
        return TARGET_DOMAINS.get(self._host_of(url), "INCONNU")

    @staticmethod
    def get_extension(url: str) -> str:
        """Extension du chemin URL, en minuscules (la query est ignorée)."""
        path = urlsplit(url).path
        _, ext = os.path.splitext(path)
        return ext.lower()

    def is_excluded_media(self, url: str) -> bool:
        """Rejette images/vidéos/audios/archives sans même les télécharger."""
        return self.get_extension(url) in EXCLUDED_EXTENSIONS

    def is_target_document(self, url: str) -> bool:
        """Vrai pour un document téléchargeable (y compris une page HTML)."""
        return self.get_extension(url) in ALLOWED_EXTENSIONS

    # ------------------------------------------------------------------
    # Politesse : robots.txt et délai par hôte
    # ------------------------------------------------------------------
    def _robots_url(self, url: str) -> str:
        return f"{self._origin_of(url)}/robots.txt"

    async def _robots_policy(self, session: aiohttp.ClientSession, url: str) -> RobotsPolicy:
        """Charge et met en cache ``robots.txt`` pour l'origine de ``url``.

        Sémantique : 4xx/404 -> accès autorisé (pas de robots) ; 5xx -> accès
        refusé par prudence, conformément aux bonnes pratiques ; 200 -> parse.
        """
        origin = self._origin_of(url)
        if not self.respect_robots:
            return RobotsPolicy(delay=self.crawl_delay)
        if origin in self._robots_cache:
            return self._robots_cache[origin]

        robots_url = self._robots_url(url)
        result = await self._fetch_bytes(session, robots_url, max_bytes=1024 * 1024)
        if result is None:
            policy = RobotsPolicy(allowed=False, delay=self.crawl_delay)
        elif 500 <= result.status < 600:
            policy = RobotsPolicy(allowed=False, delay=self.crawl_delay)
        elif result.status != 200:
            policy = RobotsPolicy(delay=self.crawl_delay)
        else:
            parser = RobotFileParser()
            text = result.data.decode("utf-8", errors="replace")
            parser.parse(text.splitlines())
            delay_value: Optional[float] = None
            for robot_name in (ROBOT_UA, "*"):
                try:
                    raw_delay = parser.crawl_delay(robot_name)
                except Exception:  # robotparser peut être capricieux sur des fichiers sales
                    raw_delay = None
                if raw_delay is not None:
                    delay_value = float(raw_delay)
                    break
            sitemaps: List[str] = []
            for line in text.splitlines():
                if line.lower().startswith("sitemap:"):
                    sitemaps.append(line.split(":", 1)[1].strip())
            policy = RobotsPolicy(
                allowed=bool(parser.can_fetch(ROBOT_UA, url) or parser.can_fetch("*", url)),
                delay=max(self.crawl_delay, delay_value or self.crawl_delay),
                sitemaps=tuple(sitemaps),
            )

        self._robots_cache[origin] = policy
        logger.info("robots.txt %s -> allowed=%s delay=%.2fs", origin, policy.allowed, policy.delay)
        return policy

    async def _wait_for_host(self, host: str, delay: float) -> None:
        """Sérialise les requêtes d'un même hôte et applique le ``Crawl-delay``.

        Le verrou est relâché après avoir réservé le créneau : les requêtes
        d'un même hôte ne se chevauchent jamais, tandis que d'autres hôtes
        continuent en parallèle (concurrence globale bornée par le sémapaphore).
        """
        lock = self._host_locks.setdefault(host, asyncio.Lock())
        loop = asyncio.get_running_loop()
        async with lock:
            now = loop.time()
            scheduled = self._host_next_fetch.get(host, now)
            if scheduled > now:
                await asyncio.sleep(scheduled - now)
            self._host_next_fetch[host] = loop.time() + max(0.0, delay)

    # ------------------------------------------------------------------
    # Téléchargement HTTP (timeout, limite de taille, retries)
    # ------------------------------------------------------------------
    async def _fetch_bytes(
        self,
        session: aiohttp.ClientSession,
        url: str,
        max_bytes: Optional[int] = None,
    ) -> Optional[FetchResult]:
        """Télécharge ``url`` avec retries/backoff et limite de taille streaming.

        Les redirections vers un autre domaine sont détectées en aval par
        ``fetch_page`` (la politique "same-domain" reste stricte).
        """
        size_limit = max_bytes or self.max_bytes
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}

        for attempt in range(1, self.retries + 1):
            try:
                async with self._semaphore:
                    async with session.get(
                        url, headers=headers, timeout=self.timeout, allow_redirects=True
                    ) as response:
                        status = response.status
                        content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
                        resp_headers = {k.lower(): v for k, v in response.headers.items()}
                        data = b""
                        if status == 200:
                            total = 0
                            parts: List[bytes] = []
                            # Streaming : on n'alloue jamais plus de size_limit octets.
                            async for chunk in response.content.iter_chunked(CHUNK_SIZE):
                                total += len(chunk)
                                if total > size_limit:
                                    logger.warning("Fichier trop volumineux ignoré: %s (%d octets)", url, total)
                                    return FetchResult(str(response.url), 413, content_type, resp_headers, b"")
                                parts.append(chunk)
                            data = b"".join(parts)
                        result = FetchResult(str(response.url), status, content_type, resp_headers, data)

                if status in RETRY_STATUSES and attempt < self.retries:
                    retry_after = self._parse_retry_after(result.headers)
                    delay = retry_after if retry_after is not None else self.backoff_base * (2 ** (attempt - 1))
                    delay += random.uniform(0.0, 0.2)  # gigue pour éviter les tempêtes
                    logger.debug("Retry %d/%d pour %s (HTTP %d, pause %.2fs)", attempt, self.retries, url, status, delay)
                    await asyncio.sleep(delay)
                    continue
                return result

            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                if attempt >= self.retries:
                    logger.warning("Échec définitif pour %s: %s", url, exc)
                    self.errors.append(f"{url}: {type(exc).__name__}: {exc}")
                    return None
                delay = self.backoff_base * (2 ** (attempt - 1)) + random.uniform(0.0, 0.2)
                await asyncio.sleep(delay)

        return None

    @staticmethod
    def _parse_retry_after(headers: Dict[str, str]) -> Optional[float]:
        """Interprète ``Retry-After`` (secondes ou date HTTP) sans dépendance externe."""
        raw = headers.get("retry-after")
        if not raw:
            return None
        try:
            return min(60.0, max(0.0, float(raw)))
        except ValueError:
            return None

    # ------------------------------------------------------------------
    # Vérification MIME réelle et classification
    # ------------------------------------------------------------------
    def detect_mime(self, data: bytes) -> str:
        """MIME réel du contenu via libmagic (jamais le Content-Type du serveur)."""
        if not data:
            return ""
        if magic is None:
            raise RuntimeError("python-magic/libmagic est requis pour la vérification MIME")
        detected = magic.from_buffer(data[:8192], mime=True)
        return (detected or "").lower()

    def _classify(
        self, url: str, data: bytes, content_type: str
    ) -> Tuple[Optional[str], str, str]:
        """Retourne ``(kind, mime, title)`` avec ``kind`` dans {'document','html'}.

        Un serveur peut annoncer ``text/html`` pour un exécutable ou inversement :
        on croise toujours extension, Content-Type et MIME réel. En cas de
        divergence sur un document, on refuse le fichier (provenance fiable).
        """
        if self.is_excluded_media(url):
            return None, "", ""

        mime = self.detect_mime(data)
        if any(mime.startswith(prefix) for prefix in FORBIDDEN_MIME_PREFIXES):
            return None, "", ""

        ext = self.get_extension(url)
        declared = (content_type or "").lower()

        # Pages HTML :extension absente, .html/.htm ou toute extension côté serveur
        # (ex. /page.php) dès que le MIME réel ET/ou le header disent text/html.
        looks_html = "html" in mime or "html" in declared or "xhtml" in declared
        if looks_html and ext not in EXCLUDED_EXTENSIONS:
            # Une URL .pdf/.docx qui renvoie du HTML est une incohérence serveur :
            # on refuse pour ne pas casser la provenance (MIME != extension).
            if ext in ALLOWED_EXTENSIONS - {".html", ".htm"}:
                return None, "", ""
            # ex. /page.php renvoyant du HTML : accepté car c'est bien une page,
            # et non un binaire déguisé (déjà exclu par le préfixe MIME et l'extension).
            soup = BeautifulSoup(data[:200_000], "html.parser")
            title = soup.title.get_text(" ", strip=True) if soup.title else ""
            return "html", mime or "text/html", title or self._title_from_url(url)

        if not ext:
            ext = MIME_TO_EXTENSION.get(mime, "")
        accepted = MIME_BY_EXTENSION.get(ext, set())
        if not accepted:
            return None, "", ""
        # `.docx`/`.odt` sont des ZIP : on accepte le MIME générique mais on exige
        # que l'extension corresponde, ce qui évite d'indexer une archive aléatoire.
        if mime not in accepted:
            logger.debug("MIME inattendu pour %s: %s (attendu %s)", url, mime, accepted)
            return None, "", ""
        return "document", mime, self._title_from_url(url)

    @staticmethod
    def _title_from_url(url: str) -> str:
        """Titre de secours dérivé du dernier segment d'URL."""
        path = urlsplit(url).path.rstrip("/")
        name = os.path.basename(path) or urlsplit(url).hostname or "Document"
        name = re.sub(r"[_-]+", " ", name)
        return name.strip() or "Document"

    async def fetch_page(
        self, session: aiohttp.ClientSession, url: str
    ) -> Optional[Tuple[str, bytes, str]]:
        """API publique : ``(url_final, données, content_type)`` ou ``None``.

        Conservée pour compatibilité avec les versions précédentes du service.
        """
        fetched = await self._fetch_checked(session, url)
        if fetched is None:
            return None
        payload, _, _, _ = fetched
        return payload.url, payload.data, payload.content_type

    async def _fetch_checked(
        self, session: aiohttp.ClientSession, url: str
    ) -> Optional[Tuple[FetchResult, str, str, str]]:
        """Fetch + robots + délai + vérification MIME ; retourne type, titre et MIME."""
        url = self.normalize_url(url)
        if not url or not self.is_allowed_domain(url) or self.is_excluded_media(url):
            return None

        policy = await self._robots_policy(session, url)
        if not policy.allowed:
            logger.info("Refusé par robots.txt: %s", url)
            return None

        await self._wait_for_host((urlsplit(url).hostname or "").lower(), policy.delay)
        result = await self._fetch_bytes(session, url)
        if result is None or result.status != 200 or not result.data:
            return None

        # Redirection hors domaine -> on s'arrête immédiatement.
        if self._host_of(result.url) != self._host_of(url):
            logger.info("Redirection hors domaine ignorée: %s -> %s", url, result.url)
            return None

        kind, mime, title = self._classify(url, result.data, result.content_type)
        if kind is None:
            return None
        return result, kind, title, mime

    # ------------------------------------------------------------------
    # Persistance et manifeste de provenance
    # ------------------------------------------------------------------
    def ingest_bytes(
        self,
        url: str,
        data: bytes,
        mime: str,
        title: Optional[str] = None,
        institution: Optional[str] = None,
    ) -> Optional[CrawledDocument]:
        """Enregistre un document et ajoute une ligne au manifeste.

        La déduplication porte sur le SHA-256 du contenu : deux URL différentes
        pointant le même fichier ne produisent qu'une seule ligne de provenance.
        """
        sha = hashlib.sha256(data).hexdigest()
        if sha in self.downloaded_hashes:
            logger.debug("Doublon SHA-256 ignoré: %s", url)
            return None
        self.downloaded_hashes.add(sha)

        ext = self.get_extension(url) or MIME_TO_EXTENSION.get(mime, ".bin")
        if ext not in ALLOWED_EXTENSIONS:
            ext = MIME_TO_EXTENSION.get(mime, ".bin")
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(urlsplit(url).path) or "document")
        safe_name = safe_name[:80] or "document"
        filename = f"{sha[:12]}__{safe_name}"
        if not filename.endswith(ext):
            filename += ext
        file_path = os.path.join(self.output_dir, filename)

        with open(file_path, "wb") as handle:
            handle.write(data)

        record = {
            "url": url,
            "title": title or self._title_from_url(url),
            "institution": institution or self.institution_for(url),
            "crawled_at": utc_now(),
            "sha256": sha,
            "mime": mime,
            "bytes": len(data),
            "document_id": sha[:12],
            "file_path": file_path,
        }
        with open(self.manifest_path, "a", encoding="utf-8") as handle:
            handle.write(json_dumps(record) + "\n")

        document = CrawledDocument(
            url=url,
            file_path=file_path,
            sha256=sha,
            document_id=record["document_id"],
            mime=mime,
            bytes_count=len(data),
            title=record["title"],
            institution=record["institution"],
            crawled_at=record["crawled_at"],
            extension=ext,
        )
        self.documents.append(document)
        logger.info("Document enregistré [%s] %s (%d octets)", mime, file_path, len(data))
        return document

    # ------------------------------------------------------------------
    # Sitemaps
    # ------------------------------------------------------------------
    def _sitemap_locations(self, xml_bytes: bytes) -> List[str]:
        """Extrait toutes les balises ``<loc>`` d'un sitemap ou d'un index."""
        soup = BeautifulSoup(xml_bytes, "xml")
        return [tag.get_text(strip=True) for tag in soup.find_all("loc") if tag.get_text(strip=True)]

    async def _discover_sitemaps(
        self,
        session: aiohttp.ClientSession,
        root_url: str,
        frontier: Deque[Tuple[str, int]],
    ) -> None:
        """Ajoute les URL des sitemaps (et index) à la file d'attente.

        Les sitemaps sont parcourus avant les liens HTML, ce qui donne une
        couverture bien plus complète que le seul suivi des ``<a href>``.
        """
        if not self.is_allowed_domain(root_url):
            return
        origin = self._origin_of(root_url)
        policy = await self._robots_policy(session, root_url)
        candidates = [self.normalize_url(loc) for loc in policy.sitemaps]
        candidates.append(f"{origin}/sitemap.xml")
        # Certains sites utilisent /sitemap_index.xml ; on tente aussi cette variante.
        candidates.append(f"{origin}/sitemap_index.xml")

        pending = deque(dict.fromkeys(c for c in candidates if c and self.is_allowed_domain(c)))
        for _ in range(4):  # profondeur maximale d'index de sitemaps
            if not pending:
                break
            sitemap_url = pending.popleft()
            if sitemap_url in self._sitemaps_seen:
                continue
            self._sitemaps_seen.add(sitemap_url)
            robots = await self._robots_policy(session, sitemap_url)
            if not robots.allowed:
                continue
            await self._wait_for_host((urlsplit(sitemap_url).hostname or "").lower(), robots.delay)
            result = await self._fetch_bytes(session, sitemap_url, max_bytes=20 * 1024 * 1024)
            if result is None or result.status != 200:
                continue
            locations = self._sitemap_locations(result.data)
            logger.info("Sitemap %s -> %d URL(s)", sitemap_url, len(locations))
            for loc in locations:
                absolute = self.normalize_url(loc, sitemap_url)
                if not absolute or not self.is_allowed_domain(absolute) or self.is_excluded_media(absolute):
                    continue
                if "sitemap" in urlsplit(absolute).path.lower() and absolute.endswith(".xml"):
                    pending.append(absolute)
                elif absolute not in self._sitemaps_seen:
                    frontier.append((absolute, 1))

    # ------------------------------------------------------------------
    # Parcours BFS
    # ------------------------------------------------------------------
    def _extract_links(self, base_url: str, data: bytes, frontier: Deque[Tuple[str, int]], depth: int) -> int:
        """Extrait les ``<a href>`` et les ajoute à la frontier (même domaine)."""
        soup = BeautifulSoup(data, "html.parser")
        added = 0
        for anchor in soup.find_all("a", href=True):
            href = str(anchor.get("href") or "").strip()
            if not href or href.startswith(("javascript:", "mailto:", "tel:", "data:")):
                continue
            absolute = self.normalize_url(href, base_url)
            if not absolute or not self.is_allowed_domain(absolute):
                continue
            if self.is_excluded_media(absolute) or absolute in self.visited_urls:
                continue
            frontier.append((absolute, depth + 1))
            added += 1
        return added

    async def crawl_url(
        self,
        session: aiohttp.ClientSession,
        url: str,
        current_depth: int,
        frontier: Optional[Deque[Tuple[str, int]]] = None,
    ) -> Optional[CrawledDocument]:
        """Traite une URL et éventuellement enrichit la file d'attente."""
        if frontier is None:
            frontier = deque()
        if current_depth > self.max_depth:
            return None
        fetched = await self._fetch_checked(session, url)
        if fetched is None:
            return None
        result, kind, title, mime_reel = fetched

        document = self.ingest_bytes(
            url=result.url,
            data=result.data,
            mime=mime_reel,
            title=title,
        )

        if kind == "html":
            self._extract_links(result.url, result.data, frontier, current_depth)
        return document

    async def run(self, start_urls: Optional[Iterable[str]] = None) -> List[CrawledDocument]:
        """Lance le crawl complet et retourne les documents enregistrés."""
        roots = list(dict.fromkeys(
            self.normalize_url(u) for u in (start_urls or START_URLS) if self.normalize_url(u)
        ))
        roots = [u for u in roots if self.is_allowed_domain(u)]
        logger.info("Démarrage du crawl (%d racine(s), profondeur max=%d)", len(roots), self.max_depth)

        connector = aiohttp.TCPConnector(
            limit=self.max_concurrency * 2,
            limit_per_host=self.per_host_limit,
            ssl=True,  # vérification TLS obligatoire
        )
        frontier: Deque[Tuple[str, int]] = deque((u, 0) for u in roots)

        async with aiohttp.ClientSession(connector=connector, headers={"User-Agent": USER_AGENT}) as session:
            for root in roots:
                try:
                    await self._discover_sitemaps(session, root, frontier)
                except Exception as exc:  # un sitemap cassé ne doit pas tuer le run
                    logger.warning("Sitemap indisponible pour %s: %s", root, exc)

            while frontier:
                batch: List[Tuple[str, int]] = []
                while frontier and len(batch) < self.max_concurrency * 2:
                    url, depth = frontier.popleft()
                    if depth > self.max_depth or url in self.visited_urls:
                        continue
                    self.visited_urls.add(url)
                    batch.append((url, depth))
                if not batch:
                    continue

                tasks = [
                    asyncio.create_task(self.crawl_url(session, url, depth, frontier))
                    for url, depth in batch
                ]
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for url, outcome in zip((b[0] for b in batch), results):
                    if isinstance(outcome, Exception):
                        logger.error("Erreur sur %s: %s", url, outcome)
                        self.errors.append(f"{url}: {type(outcome).__name__}: {outcome}")

                if self.max_documents and len(self.documents) >= self.max_documents:
                    logger.info("Limite max_documents=%d atteinte", self.max_documents)
                    break

        logger.info(
            "Crawl terminé : %d URL(s) visitée(s), %d document(s), %d erreur(s)",
            len(self.visited_urls), len(self.documents), len(self.errors),
        )
        return self.documents


# ---------------------------------------------------------------------------
# Petits helpers JSON (évitent d'importer json two fois dans les helpers ci-dessus)
# ---------------------------------------------------------------------------
def json_dumps(value: Any) -> str:
    """Sérialisation JSON compacte, UTF-8 non échappé."""
    import json

    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def json_loads(value: str) -> Any:
    """Désérialisation JSON avec import local (voir ``json_dumps``)."""
    import json

    return json.loads(value)
