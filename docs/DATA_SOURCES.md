# Sources de données officielles ingérées

> Généré par `scripts/generate_docs.py` à partir du manifest JSONL du crawler.
> Ces URL sont les **seules** sources autorisées pour les réponses du RAG.

## État : corpus non encore ingéré

Lancer `make ingest` pour télécharger et indexer les documents officiels.
Le manifest sera alors écrit dans `data/scraped/manifest.jsonl`.

Domaines autorisés (crawl récursif, robots.txt respecté, aucun média) :

- https://www.iit.tn
- https://www.isb.tn
- https://www.2i2s.tn
- https://nau.tn (apex canonique ; `www.nau.tn` a un certificat invalide)
- https://www.isa.tn
