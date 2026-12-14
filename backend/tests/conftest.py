import os
import subprocess
import uuid

import psycopg
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url


@pytest.fixture(scope="session")
def test_database():
    base = os.environ.get("TEST_DATABASE_URL")
    if not base:
        pytest.skip("Set TEST_DATABASE_URL to run real PostgreSQL/pgvector integration tests")
    admin_url = make_url(base)
    name = "vulkan_rag_test_" + uuid.uuid4().hex[:12]
    connect = admin_url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(connect, autocommit=True) as admin:
        admin.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name)))
    url = admin_url.set(database=name).render_as_string(hide_password=False)
    try:
        migration = subprocess.run(
            [".venv/bin/alembic", "upgrade", "head"],
            env={"PATH": os.environ.get("PATH", ""), "DATABASE_URL": url},
            capture_output=True,
        )
        if migration.returncode:
            pytest.fail(
                "Test database migration failed; run migrations against a disposable database to inspect it.",
                pytrace=False,
            )
        yield url
    finally:
        with psycopg.connect(connect, autocommit=True) as admin:
            admin.execute(
                psycopg.sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                    psycopg.sql.Identifier(name)
                )
            )


@pytest_asyncio.fixture
async def database(test_database, monkeypatch):
    from app.config import settings
    from app.db import session_factory

    monkeypatch.setenv("DATABASE_URL", test_database)
    monkeypatch.setenv("EMBEDDING_BASE_URL", "https://test.invalid/v1")
    monkeypatch.setenv("EMBEDDING_API_KEY", "test-only")
    monkeypatch.setenv("EMBEDDING_MODEL", "test-embedding")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "3")
    monkeypatch.setenv("GENERATION_BASE_URL", "https://test.invalid/v1")
    monkeypatch.setenv("GENERATION_API_KEY", "test-only")
    monkeypatch.setenv("GENERATION_MODEL", "test-generation")
    settings.cache_clear()
    session_factory.cache_clear()
    factory = session_factory()
    async with factory() as db:
        await db.execute(
            text("TRUNCATE messages, conversations, chunks, builds, embedding_cache CASCADE")
        )
        await db.commit()
    yield factory
    await factory.kw["bind"].dispose()
    session_factory.cache_clear()
    settings.cache_clear()
