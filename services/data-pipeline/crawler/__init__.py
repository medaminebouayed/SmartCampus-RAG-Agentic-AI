"""Package du crawleur SmartCampus.

Expose :class:`SmartCampusSpider`, le crawl asynchrone récursif qui produit le
manifeste JSONL de provenance utilisé par toutes les étapes suivantes.
"""

from .spider import SmartCampusSpider, START_URLS, TARGET_DOMAINS

__all__ = ["SmartCampusSpider", "START_URLS", "TARGET_DOMAINS"]
