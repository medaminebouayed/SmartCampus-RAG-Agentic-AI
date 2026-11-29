"""Package applicatif du microservice de notifications SmartCampus.

Contient :
* `core` : configuration, erreurs standardisées, métriques et sécurité ;
* `templates` : modèles de messages français / derja / arabizi ;
* `service` : envoi SMTP, idempotence Redis et job de relances ;
* `main` : application FastAPI (routes internes, healthchecks, metrics).
"""
