"""Fixtures pytest partagées pour le service core-backend.

La base de test est SQLite en mémoire, partagée entre toutes les connexions
grâce à ``StaticPool``. Les tests n'ont besoin d'aucune infrastructure externe
(PostgreSQL, Redis, MinIO, ClamAV ou service IA).
"""

import os
import sys

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

# Add service directory to python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Le mode test doit être actif AVANT l'import de l'application : en production
# ``Settings`` refuse les secrets par défaut, et la CI ne fournit pas de `.env`.
# ``setdefault`` laisse un développeur forcer TESTING=false s'il le souhaite.
os.environ.setdefault("TESTING", "true")
os.environ.setdefault("APP_ENV", "test")

from app.db.base import Base, get_db
from app.main import app

# In-memory test SQLite async engine
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False
)

async def override_get_db():
    async with TestingSessionLocal() as session:
        yield session

app.dependency_overrides[get_db] = override_get_db

@pytest.fixture(autouse=True, scope="session")
def setup_test_db():
    """Crée toutes les tables une seule fois pour l'ensemble de la suite."""
    import asyncio

    async def _init_models():
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_init_models())


@pytest_asyncio.fixture
async def db_session():
    """Fournit une session SQLite isolée aux tests qui créent leurs fixtures.

    Le catalogue de formations n'étant plus semé (les faits officiels viennent
    uniquement de l'ingestion), les tests qui en ont besoin insèrent leurs
    propres données via cette fixture.
    """
    async with TestingSessionLocal() as session:
        yield session
