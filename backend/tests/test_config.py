import pytest
from config import sqlalchemy_database_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "postgres://user:pass@host:5432/db",
            "postgresql+psycopg2://user:pass@host:5432/db",
        ),
        (
            "postgresql://user:pass@host:5432/db",
            "postgresql+psycopg2://user:pass@host:5432/db",
        ),
        ("sqlite:///./local.db", "sqlite:///./local.db"),
        (
            "postgresql+psycopg://user:pass@host:5432/db",
            "postgresql+psycopg://user:pass@host:5432/db",
        ),
    ],
)
def test_sqlalchemy_database_url_selects_installed_postgres_driver(url, expected):
    assert sqlalchemy_database_url(url) == expected
