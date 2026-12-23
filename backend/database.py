from typing import Generator

from config import settings, sqlalchemy_database_url
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

# Create engine
engine_options = {"echo": settings.DEBUG}
if settings.DATABASE_URL.startswith("sqlite"):
    engine_options["connect_args"] = {"check_same_thread": False}
    if ":memory:" in settings.DATABASE_URL:
        engine_options["poolclass"] = StaticPool
else:
    # Railway and other managed Postgres hosts can restart database instances;
    # validate connections before reusing them from the SQLAlchemy pool.
    engine_options.update({"pool_pre_ping": True, "pool_recycle": 300})
engine = create_engine(sqlalchemy_database_url(settings.DATABASE_URL), **engine_options)

if engine.dialect.name == "sqlite":

    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")


# Create session factory
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

# Create base class for models
Base = declarative_base()


def get_db() -> Generator:
    """Dependency for database sessions in FastAPI routes"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


async def init_db():
    """Initialize database tables"""
    # Import models before create_all so SQLAlchemy has registered every table,
    # including when the application is packaged as a frozen executable.
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)


async def close_db():
    """Close database connection"""
    engine.dispose()
