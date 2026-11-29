"""
SmartCampus AI — microservice `rag-service` (port interne 8002).

Ce paquet contient le moteur RAG « fusionné » décrit dans `RAG_ARCHITECTURE.md`
et dans `docs/CONTRACTS.md` (sections 3, 4, 7 et 8) :

* les 5 phases architecturales (baseline vectorielle, recherche hybride,
  raisonnement multi-requêtes/CRAG, connaissances structurées graphe/SQL,
  orchestration adaptative et auto-réflexion) ;
* les contrats HTTP d'indexation, d'interrogation, de santé et de métriques ;
* le format d'erreur standardisé de tous les services SmartCampus.

Ce fichier est volontairement minimal : il ne charge aucune dépendance lourde
(embeddings, Qdrant, Neo4j) afin que les tests unitaires hors ligne puissent
importer les modules du service sans démarrer d'infrastructure externe.
"""
