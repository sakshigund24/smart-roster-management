import os
import sys
import tempfile

# Tests run on a throw-away SQLite file; the same SQLAlchemy code runs on PostgreSQL in production.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["AUTO_SEED"] = "false"
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from datetime import date  # noqa: E402

import pytest  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.seed import seed  # noqa: E402

TODAY = date(2026, 12, 6)   # -> demo month January 2027


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    s = SessionLocal()
    seed(s, TODAY)
    yield s
    s.close()


@pytest.fixture()
def client(db):
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)
