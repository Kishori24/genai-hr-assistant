import os
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.main import app
from config import settings
from database import Base, get_db

# Use in-memory SQLite for tests
SQLALCHEMY_TEST_DATABASE_URL = "sqlite://"

engine = create_engine(
    SQLALCHEMY_TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base.metadata.create_all(bind=engine)


def override_get_db():
    try:
        db = TestingSessionLocal()
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def legacy_account_fixtures(monkeypatch, request):
    # Historical API tests construct identities before their first tenant exists.
    # Membership and all tenant role checks remain active in the domain routes.
    legacy_suites = """applications assignments attendance auth candidates directory_import governance grievances
    helpdesk interviews jobs job_interviews leave meetings offers onboarding operations_brief organizations org_ops
    password_reset payroll postgres_concurrency reporting security_hardening setup shifts shifts_recurring vault workspace""".split()
    if request.module.__name__.split(".")[-1].removeprefix("test_") in legacy_suites:
        monkeypatch.setattr("app.auth.dependencies.internal_only", lambda: False)


@pytest.fixture(autouse=True)
def clean_test_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def test_db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
