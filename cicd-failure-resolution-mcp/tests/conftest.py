"""Shared fixtures. Every test uses a temporary database."""

from pathlib import Path

import pytest

from cicd_mcp.database import FailureDatabase
from cicd_mcp.tools import PipelineTools

SAMPLES = Path(__file__).resolve().parents[1] / "sample_logs"


def read_sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


@pytest.fixture
def db(tmp_path: Path) -> FailureDatabase:
    database = FailureDatabase(tmp_path / "test.db")
    database.initialize()
    return database


@pytest.fixture
def tools(db: FailureDatabase) -> PipelineTools:
    return PipelineTools(db)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
