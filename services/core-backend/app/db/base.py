"""Moteurs SQLAlchemy et fourniture de session par requête.

En production le service utilise PostgreSQL (asyncpg) avec un pool préchauffé.
En mode ``TESTING``, un moteur SQLite en mémoire est créé : la suite pytest ne
nécessite ni PostgreSQL, ni Redis, ni aucune autre infrastructure externe.

La session est engagée automatiquement à la fin de chaque requête et
annulée en cas d'exception, ce qui garantit l'atomicité des opérations
métier (conversion visiteur → candidat, rotation des jetons, etc.).
"""

from typing import AsyncGenerator

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.config import settings

# En test, SQLite remplace PostgreSQL ; en production, la configuration prime.
ASYNC_URL = (
    "sqlite+aiosqlite:///:memory:" if settings.TESTING else settings.database_url
)
SYNC_URL = (
    "sqlite:///:memory:" if settings.TESTING else settings.database_url_sync
)

_options_async = dict(echo=settings.DEBUG, future=True, pool_pre_ping=True)
_options_sync = dict(echo=False, pool_pre_ping=True)
if settings.TESTING:
    # Mémoire partagée entre connexions : indispensable pour `:memory:` en SQLite.
    _options_async.update(connect_args={"check_same_thread": False}, poolclass=StaticPool)
    _options_sync.update(connect_args={"check_same_thread": False}, poolclass=StaticPool)
else:
    _options_async.update(pool_size=20, max_overflow=10)

async_engine = create_async_engine(ASYNC_URL, **_options_async)
"""Moteur asynchrone utilisé par tous les endpoints."""

AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)
"""Fabrique de sessions asynchrones par requête."""

sync_engine = create_engine(SYNC_URL, **_options_sync)
"""Moteur synchrone réservé aux migrations et à l'amorçage initial."""

SyncSessionLocal = sessionmaker(bind=sync_engine, autocommit=False, autoflush=False)
"""Fabrique de sessions synchrones pour ``seed_database``."""

Base = declarative_base()
"""Classe de base déclarative de tous les modèles ORM."""


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dépendance FastAPI : ouvre, engage/annule et ferme une session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
