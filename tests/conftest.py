import os
from pathlib import Path

import pytest


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture
def demo_files():
    return FIXTURES


@pytest.fixture
def pg_url():
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("Set DATABASE_URL or run pytest with Docker Compose")
    return url
