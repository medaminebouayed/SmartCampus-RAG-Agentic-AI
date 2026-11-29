"""Tests de non-régression des composants historiques du pipeline.

Ils garantissent que la reconstruction conserve les comportements attendus :
domaines autorisés, exclusion des médias, nettoyage NFKC, chunks hiérarchiques
avec préfixe contextuel et extraction HTML sans pied de page.
"""

import os
import sys

# Le service n'est pas installé comme paquet : on ajoute sa racine au path.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from crawler.spider import SmartCampusSpider
from extractors.html_extractor import HTMLExtractor
from preprocessor.chunker import HierarchicalChunker
from preprocessor.text_cleaner import TextCleaner


def test_spider_filters():
    """Seuls les cinq domaines sont autorisés ; images/vidéos sont exclues."""
    spider = SmartCampusSpider()
    for url in (
        "https://iit.tn/formations/genie-informatique",
        "https://isb.tn/licence-bi",
        "https://2i2s.tn/cycle-ingenieur",
        "https://nau.tn",
        "https://isa.tn",
    ):
        assert spider.is_allowed_domain(url) is True
    for url in ("https://google.com", "https://facebook.com"):
        assert spider.is_allowed_domain(url) is False

    for url in (
        "https://iit.tn/assets/campus.jpg",
        "https://iit.tn/assets/logo.png",
        "https://iit.tn/assets/promo.mp4",
        "https://iit.tn/assets/clip.webm",
    ):
        assert spider.is_excluded_media(url) is True

    for url in (
        "https://iit.tn/docs/brochure_2026.pdf",
        "https://iit.tn/docs/programme.docx",
        "https://iit.tn/docs/syllabus.txt",
    ):
        assert spider.is_target_document(url) is True


def test_text_cleaner():
    """Le nettoyage supprime la pagination et normalise les espaces."""
    raw_text = "Page 1 / 4 \n\n\n\n  Universite Nord-Americaine Privee   \n\n  Génie   Informatique   "
    cleaned = TextCleaner.clean(raw_text)
    assert "Page 1 / 4" not in cleaned
    assert "Génie Informatique" in cleaned


def test_hierarchical_chunker():
    """Le chunker produit un parent et des enfants avec le préfixe contextuel."""
    chunker = HierarchicalChunker(parent_size=200, child_size=50)
    sample_text = (
        "Le cycle d'ingénieur en Génie Informatique de l'IIT offre une formation de pointe "
        "en intelligence artificielle, génie logiciel et cloud computing pour former des leaders technologiques."
    )
    chunks = chunker.chunk_document(sample_text, {
        "document_id": "doc_test_1",
        "title": "Programme Génie Info",
        "etablissement": "IIT",
    })

    assert len(chunks) > 0
    first_chunk = chunks[0]
    assert "parent_id" in first_chunk
    assert "full_parent_text" in first_chunk
    assert "[Établissement: IIT | Document: Programme Génie Info]" in first_chunk["content"]


def test_html_extractor():
    """L'extracteur HTML retire navigation et pied de page mais garde le contenu."""
    sample_html = """
    <html>
        <head><title>Formations IIT</title></head>
        <body>
            <nav><a href="/home">Home</a></nav>
            <h1>Cycle Ingénieur Informatique</h1>
            <p>Formation d'excellence accréditée par l'Ordre des Ingénieurs de Tunisie.</p>
            <footer>Contact IIT Sfax</footer>
        </body>
    </html>
    """
    res = HTMLExtractor.extract(sample_html, "https://iit.tn/info")
    assert res["title"] == "Formations IIT"
    assert "Cycle Ingénieur Informatique" in res["full_text"]
    assert "Contact IIT Sfax" not in res["full_text"]
