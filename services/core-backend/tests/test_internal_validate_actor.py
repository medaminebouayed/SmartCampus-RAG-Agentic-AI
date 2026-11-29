"""Tests hors-ligne de l'outil interne ``validate_actor``.

Aucun service externe n'est contacté : la base est simulée par un objet
``AsyncSession`` factice et les jetons sont signés localement avec la clé de
test. Ces tests vérifient surtout que le rôle fourni par l'appelant n'est
**jamais** fait confiance (le contrat §5 de docs/CONTRACTS.md l'interdit).
"""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_visitor_session_token,
)
from app.db.models import RoleEnum
from app.schemas.internal import ToolActor
from app.services.agent_tools import validate_actor


class _ResultatFactice:
    """Mini-résultat SQLAlchemy : ``scalar_one_or_none`` renvoie la fixture."""

    def __init__(self, objet):
        self.objet = objet

    def scalar_one_or_none(self):
        return self.objet


class _SessionFactice:
    """Session asynchrone factice, sans PostgreSQL."""

    def __init__(self, objet=None):
        self.objet = objet
        self.requetes = []

    async def execute(self, requete):
        self.requetes.append(requete)
        return _ResultatFactice(self.objet)


@pytest.mark.asyncio
async def test_validate_actor_accepte_session_visiteur_et_ignore_role_declare():
    """Un jeton visiteur valide donne V, même si l'agent déclare R."""
    jeton = create_visitor_session_token("sess_visiteur_test")
    db = _SessionFactice(SimpleNamespace(id=7, sessionToken="sess_visiteur_test"))
    acteur = ToolActor(role="R", user_id=999, session_token=jeton)

    reponse = await validate_actor(db, acteur)

    assert reponse.ok is True
    assert reponse.error is None
    assert reponse.result == {
        "role": "V",
        "user_id": None,
        "session_token": jeton,
    }


@pytest.mark.asyncio
async def test_validate_actor_derive_le_role_depuis_la_base_pas_depuis_l_acteur():
    """Le rôle E est lu sur l'utilisateur, pas sur ``actor.role`` (R ici)."""
    jeton = create_access_token("42", "C")  # le JWT dit C, la base dit E
    utilisateur = SimpleNamespace(
        id=42,
        role=RoleEnum.E,
        is_active=True,
        date_effacement=None,
    )
    db = _SessionFactice(utilisateur)
    acteur = ToolActor(role="R", user_id=1, session_token=jeton)

    reponse = await validate_actor(db, acteur)

    assert reponse.ok is True
    assert reponse.result["role"] == "E"
    assert reponse.result["user_id"] == 42
    assert reponse.result["session_token"] == jeton


@pytest.mark.asyncio
async def test_validate_actor_refuse_un_jeton_invalide_en_200_avec_auth_002():
    """Un jeton invalide n'est pas une exception HTTP : c'est ok=false/AUTH_002."""
    reponse = await validate_actor(
        _SessionFactice(), ToolActor(role="V", session_token="jeton_invalide")
    )

    assert reponse.ok is False
    assert reponse.result is None
    assert reponse.error["code"] == "AUTH_002"
    assert "AUTH_002" in reponse.error["message"]


@pytest.mark.asyncio
async def test_validate_actor_refuse_un_jeton_expire():
    """Un access token expiré est refusé avec AUTH_002."""
    jeton = create_access_token("42", "C", expires_delta=timedelta(seconds=-1))
    reponse = await validate_actor(
        _SessionFactice(), ToolActor(role="C", session_token=jeton)
    )

    assert reponse.ok is False
    assert reponse.error["code"] == "AUTH_002"


@pytest.mark.asyncio
async def test_validate_actor_refuse_une_session_visiteur_inconnue():
    """Un JWT visiteur valide mais sans session en base est refusé."""
    jeton = create_visitor_session_token("sess_supprimee")
    reponse = await validate_actor(
        _SessionFactice(None), ToolActor(role="V", session_token=jeton)
    )

    assert reponse.ok is False
    assert reponse.error["code"] == "AUTH_002"


@pytest.mark.asyncio
async def test_validate_actor_refuse_un_compte_desactive_ou_efface():
    """Les comptes désactivés ou effacés (RGPD) ne peuvent pas ouvrir le WS."""
    jeton = create_access_token("42", "E")
    for utilisateur in (
        SimpleNamespace(id=42, role=RoleEnum.E, is_active=False, date_effacement=None),
        SimpleNamespace(
            id=42,
            role=RoleEnum.E,
            is_active=True,
            date_effacement=__import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ),
        ),
    ):
        reponse = await validate_actor(
            _SessionFactice(utilisateur), ToolActor(role="R", session_token=jeton)
        )
        assert reponse.ok is False
        assert reponse.error["code"] == "AUTH_002"


def test_endpoint_tool_rend_200_avec_erreur_authentification():
    """Le contrat HTTP impose 200 même quand l'acteur est invalide."""
    from fastapi.testclient import TestClient

    from app.api.deps import require_internal_token
    from app.db.base import get_db
    from app.main import app

    async def _db_factice():
        yield _SessionFactice(None)

    anciens = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = _db_factice
    # On neutralise uniquement le jeton interne pour ce test hors-ligne.
    app.dependency_overrides[require_internal_token] = lambda: "token_interne_test"
    try:
        with TestClient(app) as client:
            reponse = client.post(
                "/api/v1/internal/agent/tool",
                json={
                    "tool": "validate_actor",
                    "arguments": {},
                    "actor": {"role": "R", "session_token": "invalide"},
                },
            )
        assert reponse.status_code == 200
        corps = reponse.json()
        assert set(corps) == {"ok", "result", "error"}
        assert corps["ok"] is False
        assert corps["result"] is None
        assert corps["error"]["code"] == "AUTH_002"
        assert settings.ALGORITHM == "HS256"
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(anciens)
