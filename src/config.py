from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy.engine import URL


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def get_database_url() -> URL:
    """Build the database URL from the project-root .env file."""
    settings = dotenv_values(PROJECT_ROOT / ".env", interpolate=False)
    return URL.create(
        drivername="postgresql+psycopg2",
        host=settings.get("DB_HOST") or "localhost",
        port=int(settings.get("DB_PORT") or "5432"),
        database=settings.get("DB_NAME") or "finaa",
        username=settings.get("DB_USER") or None,
        password=settings.get("DB_PASSWORD") or None,
    )
