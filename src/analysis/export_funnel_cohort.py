"""Run the named queries in sql/03_funnel_cohort.sql and export their results."""

import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from src.config import PROJECT_ROOT
from src.db import get_engine

QUERY_FILE = PROJECT_ROOT / "sql" / "03_funnel_cohort.sql"
EXPORT_DIR = PROJECT_ROOT / "data" / "exports"
EXPORT_MARKER = re.compile(r"^-- export: ([a-z][a-z_]+)[ \t]*$", re.MULTILINE)


def read_queries():
    parts = EXPORT_MARKER.split(QUERY_FILE.read_text(encoding="utf-8"))
    if parts[0].strip() or len(parts) < 3:
        raise ValueError(f"Expected named export queries in {QUERY_FILE.name}")
    queries = {}
    for name, statement in zip(parts[1::2], parts[2::2], strict=True):
        query = statement.strip().removesuffix(";")
        if name in queries or not query:
            raise ValueError(f"Duplicate or empty export query: {name}")
        queries[name] = query
    return queries


def export_queries():
    queries = read_queries()
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    engine = get_engine()
    counts = {}
    try:
        with TemporaryDirectory(prefix=".funnel-cohort-", dir=EXPORT_DIR) as staging:
            staged_files = {name: Path(staging) / f"{name}.csv" for name in queries}
            with closing(engine.raw_connection()) as connection, connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                cursor.execute("SET LOCAL TIME ZONE 'UTC'")
                for name, query in queries.items():
                    with staged_files[name].open("w", encoding="utf-8", newline="") as output:
                        cursor.copy_expert(f"COPY ({query}) TO STDOUT WITH (FORMAT CSV, HEADER TRUE)", output)
                    counts[name] = cursor.rowcount
                connection.commit()
            cohort = pd.read_csv(staged_files["weekly_cohort_retention"])
            matrix = cohort.pivot(index="cohort_week", columns="week_offset", values="retention_rate")
            matrix.columns = [f"week_{offset}" for offset in matrix.columns]
            matrix_path = Path(staging) / "weekly_cohort_retention_matrix.csv"
            matrix.to_csv(matrix_path, float_format="%.6f", lineterminator="\n")
            for file in (*staged_files.values(), matrix_path):
                file.replace(EXPORT_DIR / file.name)
    finally:
        engine.dispose()

    for name, count in counts.items():
        export = EXPORT_DIR / f"{name}.csv"
        print(f"\n{export.relative_to(PROJECT_ROOT)} ({count:,} rows)")
        print(pd.read_csv(export, nrows=5).to_string(index=False, na_rep=""))
    print(f"\n{(EXPORT_DIR / matrix_path.name).relative_to(PROJECT_ROOT)} ({len(matrix):,} cohorts)")
    print(matrix.iloc[:5, :5].to_string(na_rep=""))
    return counts


if __name__ == "__main__":
    export_queries()
