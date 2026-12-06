import os
import sys
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mph.config import world  # noqa: E402
from mph.legacy.pg import Legacy, dsn  # noqa: E402
from mph.world import build  # noqa: E402


def _pg_up() -> bool:
    try:
        with psycopg.connect(dsn(), connect_timeout=2):
            return True
    except psycopg.Error:
        return False


PG = _pg_up()
needs_pg = pytest.mark.skipif(not PG, reason="PostgreSQL not reachable at MPH_PG_DSN")


@pytest.fixture(scope="session")
def estate():
    return build(world(), "dev", 1)


@pytest.fixture(scope="session")
def heldout_estate():
    return build(world(), "heldout", 101)


@pytest.fixture(scope="session")
def legacy(estate):
    if not PG:
        pytest.skip("PostgreSQL not reachable at MPH_PG_DSN")
    L = Legacy(f"mph_test_{os.getpid()}")
    L.load(estate)
    yield L
    L.close()
