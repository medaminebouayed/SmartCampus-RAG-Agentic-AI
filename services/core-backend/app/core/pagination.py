"""Pagination standard (DOCX Table 24/25) : ?page&limit&sort + en-têtes.

Toutes les routes GET renvoyant une liste doivent poser :

* ``X-Total-Count`` : nombre total d'éléments ;
* ``Link`` : liens RFC 5988 ``prev`` / ``next`` / ``last``.

Le tri est appliqué côté base quand un modèle SQLAlchemy est fourni, ou en
mémoire pour les listes déjà matérialisées.
"""

from math import ceil
from typing import Any, List, Optional, Sequence

from fastapi import Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


class Pagination:
    """Paramètres extraits de la query-string (1-indexé, max 100 éléments)."""

    def __init__(
        self,
        page: int = Query(1, ge=1, description="Numéro de page (1-indexé)"),
        limit: int = Query(20, ge=1, le=100, description="Éléments par page (max 100)"),
        sort: str = Query("created_at:desc", description="Tri champ:asc|desc"),
    ) -> None:
        self.page = page
        self.limit = limit
        self.sort = sort

    @property
    def champ(self) -> str:
        """Nom du champ de tri (avant le séparateur ':')."""
        return self.sort.split(":", 1)[0]

    @property
    def descending(self) -> bool:
        """Vrai lorsque le tri est descendant."""
        return self.sort.split(":", 1)[-1].lower() != "asc"


def poser_entetes_pagination(
    response: Response,
    request: Request,
    total: int,
    pagination: Pagination,
) -> None:
    """Pose ``X-Total-Count`` et ``Link`` sur la réponse HTTP."""
    response.headers["X-Total-Count"] = str(total)
    pages = max(1, ceil(total / pagination.limit))
    base = str(request.url.replace(query=""))
    params = dict(request.query_params)
    liens = []

    def _url(numero: int) -> str:
        query = {**params, "page": str(numero), "limit": str(pagination.limit)}
        return f"{base}?{'&'.join(f'{cle}={valeur}' for cle, valeur in query.items())}"

    if pagination.page > 1:
        liens.append(f'<{_url(pagination.page - 1)}>; rel="prev"')
    if pagination.page < pages:
        liens.append(f'<{_url(pagination.page + 1)}>; rel="next"')
    liens.append(f'<{_url(pages)}>; rel="last"')
    response.headers["Link"] = ", ".join(liens)


def trier_liste(elements: List[Any], pagination: Pagination) -> List[Any]:
    """Trie une liste en mémoire selon ``?sort`` (tolérant aux champs absents)."""
    try:
        return sorted(
            elements,
            key=lambda elem: getattr(elem, pagination.champ, "") or "",
            reverse=pagination.descending,
        )
    except TypeError:
        return elements


def paginer_liste(
    elements: Sequence[Any],
    pagination: Pagination,
    response: Response,
    request: Request,
) -> List[Any]:
    """Trie, découpe une liste et pose les en-têtes de pagination."""
    tries = trier_liste(list(elements), pagination)
    total = len(tries)
    debut = (pagination.page - 1) * pagination.limit
    poser_entetes_pagination(response, request, total, pagination)
    return tries[debut:debut + pagination.limit]


async def paginer_requete(
    db: AsyncSession,
    requete: Any,
    modele: Any,
    pagination: Pagination,
    response: Response,
    request: Request,
) -> List[Any]:
    """Exécute une requête SQLAlchemy avec tri, limite/offset et total."""
    colonne = getattr(modele, pagination.champ, None)
    if colonne is not None:
        requete = requete.order_by(colonne.desc() if pagination.descending else colonne.asc())
    total = (await db.execute(select(func.count()).select_from(requete.subquery()))).scalar_one()
    requete = requete.offset((pagination.page - 1) * pagination.limit).limit(pagination.limit)
    resultat = await db.execute(requete)
    poser_entetes_pagination(response, request, int(total), pagination)
    return list(resultat.scalars().unique().all())
