"""
Mini-registre Prometheus (sans dépendance supplémentaire).

`docs/CONTRACTS.md` §8 impose `GET /metrics` avec, au minimum :

* le nombre de requêtes (par méthode, chemin et code HTTP) ;
* le nombre d'erreurs (par code d'erreur applicatif) ;
* la latence (histogramme buckets + somme + compteur).

L'implémentation est thread-safe : uvicorn peut servir plusieurs requêtes
simultanément, et le middleware met à jour ces compteurs avant la réponse.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from typing import Iterable

# Seuils de l'histogramme de latence, en secondes (de 5 ms à 30 s).
_LATENCY_BUCKETS: tuple[float, ...] = (
    0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0,
)


def _escape_label(value: str) -> str:
    """Échappe une valeur de label au format d'exposition Prometheus."""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class MetricsRegistry:
    """Accumule les compteurs et histogramme du service en mémoire."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, str], int] = defaultdict(int)
        self._errors: dict[str, int] = defaultdict(int)
        self._latency_counts: dict[tuple[str, str], int] = defaultdict(int)
        self._latency_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._latency_buckets: dict[tuple[str, str], list[int]] = defaultdict(
            lambda: [0] * len(_LATENCY_BUCKETS)
        )

    def observe_request(
        self, method: str, path: str, status_code: int, duration_seconds: float
    ) -> None:
        """Enregistre une requête terminée et sa latence."""
        key = (method, path, str(status_code))
        latency_key = (method, path)
        with self._lock:
            self._requests[key] += 1
            self._latency_counts[latency_key] += 1
            self._latency_sum[latency_key] += max(0.0, duration_seconds)
            for index, bound in enumerate(_LATENCY_BUCKETS):
                if duration_seconds <= bound:
                    self._latency_buckets[latency_key][index] += 1

    def observe_error(self, code: str) -> None:
        """Enregistre une erreur applicative (code `RAG_xxx`)."""
        with self._lock:
            self._errors[code] += 1

    def render(self) -> str:
        """Produit le texte d'exposition Prometheus (version 0.0.4)."""
        with self._lock:
            lines: list[str] = [
                "# HELP rag_http_requests_total Nombre total de requêtes HTTP.",
                "# TYPE rag_http_requests_total counter",
            ]
            for (method, path, status), value in sorted(self._requests.items()):
                labels = (
                    f'method="{_escape_label(method)}",'
                    f'path="{_escape_label(path)}",'
                    f'status="{_escape_label(status)}"'
                )
                lines.append(f"rag_http_requests_total{{{labels}}} {value}")

            lines.extend(
                [
                    "# HELP rag_errors_total Nombre total d'erreurs applicatives.",
                    "# TYPE rag_errors_total counter",
                ]
            )
            for code, value in sorted(self._errors.items()):
                lines.append(
                    f'rag_errors_total{{code="{_escape_label(code)}"}} {value}'
                )

            lines.extend(
                [
                    "# HELP rag_request_duration_seconds Latence des requêtes en secondes.",
                    "# TYPE rag_request_duration_seconds histogram",
                ]
            )
            for (method, path), count in sorted(self._latency_counts.items()):
                base = (
                    f'method="{_escape_label(method)}",'
                    f'path="{_escape_label(path)}"'
                )
                cumulative = self._latency_buckets[(method, path)]
                running = 0
                for bound, bucket_count in zip(_LATENCY_BUCKETS, cumulative):
                    running += bucket_count
                    lines.append(
                        "rag_request_duration_seconds_bucket"
                        f'{{{base},le="{bound:g}"}} {running}'
                    )
                lines.append(
                    f'rag_request_duration_seconds_bucket{{{base},le="+Inf"}} {count}'
                )
                lines.append(f"rag_request_duration_seconds_sum{{{base}}} {self._latency_sum[(method, path)]:.6f}")
                lines.append(f"rag_request_duration_seconds_count{{{base}}} {count}")
        return "\n".join(lines) + "\n"

    @staticmethod
    def _iter_labels(items: Iterable[tuple[str, int]]) -> str:  # pragma: no cover
        """Petit utilitaire conservé pour les tests de formatage (non utilisé en production)."""
        return "\n".join(f"{key} {value}" for key, value in items)


# Singleton partagé par le middleware et l'endpoint /metrics.
metrics = MetricsRegistry()
