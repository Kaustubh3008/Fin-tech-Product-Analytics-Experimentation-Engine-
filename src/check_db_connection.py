import sys

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .db import get_engine


def main() -> int:
    try:
        engine = get_engine()
        try:
            with engine.connect() as connection:
                print(connection.execute(text("SELECT version()")).scalar_one())
        finally:
            engine.dispose()
    except (SQLAlchemyError, ValueError) as error:
        print(f"PostgreSQL connection failed: {getattr(error, 'orig', error)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
