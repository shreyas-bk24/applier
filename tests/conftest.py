import sys
from pathlib import Path
from collections.abc import AsyncGenerator

import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    AsyncEngine,
    async_sessionmaker,
    create_async_engine,
)

# Ensure the project root is on sys.path so `app` can be imported
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db import Base


@pytest_asyncio.fixture
async def async_engine(tmp_path_factory) -> AsyncGenerator[AsyncEngine, None]:
    """
    Function-scoped async engine backed by a temporary SQLite database.
    Each test gets an isolated database.
    """
    db_dir = tmp_path_factory.mktemp("data")
    db_path = db_dir / "test.db"
    engine: AsyncEngine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}", echo=False, future=True
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def db_session(async_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """
    Per-test async SQLAlchemy session using the temporary test database.
    """
    async_session = async_sessionmaker(
        async_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )

    async with async_session() as session:
        yield session

