"""Tests unitaires du filtrage d'URL (same-domain strict)."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from crawler.spider import START_URLS, SmartCampusSpider


def test_only_exact_campaign_domains():
    """Les lookalikes et sous-domaines ne doivent jamais être crawlés."""
    spider = SmartCampusSpider()

    assert spider.is_allowed_domain("https://www.iit.tn/") is True
    assert spider.is_allowed_domain("http://isb.tn/page") is True
    # Sous-domaine et noms trompeurs : refusés.
    assert spider.is_allowed_domain("https://media.iit.tn/image.pdf") is False
    assert spider.is_allowed_domain("https://iit.tn.evil.com/") is False
    assert spider.is_allowed_domain("https://notisb.tn/") is False
    assert spider.is_allowed_domain("ftp://iit.tn/doc.pdf") is False


def test_start_urls_are_the_five_expected_sites():
    """Les racines par défaut sont exactement les cinq sites demandés."""
    assert set(START_URLS) == {
        "https://www.iit.tn",
        "https://www.isb.tn",
        "https://www.2i2s.tn",
        "https://nau.tn",
        "https://www.isa.tn",
    }


def test_normalize_url_removes_tracking_and_fragments():
    """La normalisation évite les doublons d'URL importants seulement par le tracking."""
    spider = SmartCampusSpider()
    normalized = spider.normalize_url("https://IIT.tn:443/formations?b=2&utm_source=x#section")
    assert normalized == "https://iit.tn/formations?b=2"

    absolute = spider.normalize_url("../docs/programme.pdf", "https://www.isb.tn/page/index.html")
    assert absolute == "https://www.isb.tn/docs/programme.pdf"


def test_institution_mapping():
    """Le libellé d'établissement alimente directement le manifeste."""
    spider = SmartCampusSpider()
    assert spider.institution_for("https://www.iit.tn/x") == "IIT"
    assert spider.institution_for("https://www.2i2s.tn/x") == "2I2S"
    assert spider.institution_for("https://www.nau.tn/x") == "NAU"
