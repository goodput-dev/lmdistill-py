"""Pytest configuration and fixtures for LMDistill tests."""

import asyncio
import tempfile
from pathlib import Path

import pytest

from lmdistill import ProgramRegistry


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
async def temp_db():
    """Create temporary database for testing."""
    with tempfile.NamedTemporaryFile(suffix=".duckdb", delete=False) as f:
        db_path = f.name

    yield db_path

    # Cleanup
    Path(db_path).unlink(missing_ok=True)
    Path(f"{db_path}.wal").unlink(missing_ok=True)


@pytest.fixture
async def registry(temp_db):
    """Create ProgramRegistry with temporary database."""
    reg = ProgramRegistry(temp_db)
    await reg.initialize()
    return reg
