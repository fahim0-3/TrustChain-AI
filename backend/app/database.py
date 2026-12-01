import os
from contextlib import contextmanager
from sqlalchemy import create_engine, text, select
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://trustchain:trustchain@localhost:5432/trustchain")
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionFactory = sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def SessionLocal():
    """Commit related writes together; roll everything back on an exception."""
    with SessionFactory.begin() as session:
        yield session

class Base(DeclarativeBase):
    pass

def check_database() -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False

def session_scope():
    with SessionLocal() as session:
        yield session
