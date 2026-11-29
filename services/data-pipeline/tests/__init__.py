"""Suite de tests unitaires hors-ligne du pipeline SmartCampus.

Aucun test n'ouvre de connexion réseau : le crawleur est testé sur ses
fonctions pures (filtrage, normalisation, déduplication) et la publication est
testée en mode ``dry-run``.
"""
