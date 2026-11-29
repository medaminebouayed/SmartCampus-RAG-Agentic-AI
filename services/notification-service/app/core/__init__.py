"""Briques transverses du service : config, erreurs, métriques, sécurité.

Ce package ne dépend jamais de `app.service` afin d'éviter les imports
circulaires : la couche métier importe ces primitives, pas l'inverse.
"""
