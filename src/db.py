from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from .config import get_database_url


def get_engine() -> Engine:
    """Create a SQLAlchemy engine for the configured PostgreSQL database."""
    return create_engine(get_database_url(), connect_args={"connect_timeout": 5})
