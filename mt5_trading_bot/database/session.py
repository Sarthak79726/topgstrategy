import os
from typing import Generator
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase, Session

from ..config import Config

class Base(DeclarativeBase):
    """Base declarative class for all JaduTona Algo SQLAlchemy ORM models."""
    pass

def get_engine(db_url: str = None):
    """
    Create SQLAlchemy engine with appropriate connection pool parameters.
    Supports PostgreSQL and SQLite fallbacks.
    """
    cfg = Config()
    url = db_url or cfg.DATABASE_URL or "sqlite:///./jadutona_algo.db"

    # SQLite-specific kwargs
    if url.startswith("sqlite"):
        return create_engine(
            url,
            connect_args={"check_same_thread": False}
        )

    # PostgreSQL production pool configuration
    return create_engine(
        url,
        pool_size=10,
        max_overflow=20,
        pool_pre_ping=True,
        pool_recycle=3600
    )

engine = get_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def get_db() -> Generator[Session, None, None]:
    """
    FastAPI dependency yielding a managed database session with automatic cleanup.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def init_db(target_engine=None):
    """Initialize database schema tables."""
    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)

