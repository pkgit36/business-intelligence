"""SQLAlchemy engine and session factory."""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings


def create_session_factory(settings: Settings | None = None) -> tuple[Engine, sessionmaker[Session]]:
    effective = settings or Settings()
    engine = create_engine(effective.database_url.get_secret_value(), pool_pre_ping=True)
    return engine, sessionmaker(bind=engine, expire_on_commit=False)
