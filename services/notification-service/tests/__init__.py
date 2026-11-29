"""Suite de tests hors-ligne du service de notifications.

Aucun test n'ouvre de connexion SMTP, Redis ou HTTP : les transports sont
remplacés par des objets simulés (`FakeSMTPTransport`, `FakeIdempotencyStore`).
"""
