"""Replace and reconcile the PostgreSQL raw tables from the simulated CSVs."""

import csv
import sys
from contextlib import closing
from time import perf_counter

import psycopg2
from psycopg2 import sql
from sqlalchemy.exc import SQLAlchemyError

from .config import PROJECT_ROOT
from .db import get_engine
from .simulate.generator import COLUMNS

SCHEMA_PATH = PROJECT_ROOT / "sql" / "01_schema.sql"
CSV_DIR = PROJECT_ROOT / "data" / "raw"
TABLE_DATES = {
    "users": "signup_date",
    "devices": None,
    "transactions": "txn_ts",
    "kyc_applications": "submitted_ts",
    "experiment_assignments": "assigned_ts",
    "events": "event_ts",
}
FOREIGN_KEYS = (
    ("devices", ("user_id",), "users", ("user_id",)),
    ("events", ("user_id",), "users", ("user_id",)),
    ("events", ("user_id", "device_id"), "devices", ("user_id", "device_id")),
    ("transactions", ("user_id",), "users", ("user_id",)),
    ("transactions", ("user_id", "device_id"), "devices", ("user_id", "device_id")),
    ("kyc_applications", ("user_id",), "users", ("user_id",)),
    ("experiment_assignments", ("user_id",), "users", ("user_id",)),
)


def qualified_table(table):
    return sql.Identifier("raw", table)


def copy_table(cursor, csv_path, table):
    columns = COLUMNS[table].split()
    with csv_path.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != columns:
            raise ValueError(f"{csv_path.name} has an unexpected header")
        count = 0
        for count, row in enumerate(reader, start=1):
            if len(row) != len(columns):
                raise ValueError(f"{csv_path.name}, record {count}: expected {len(columns)} fields")
        stream.seek(0)
        statement = sql.SQL("COPY {} ({}) FROM STDIN WITH (FORMAT CSV, HEADER TRUE)").format(
            qualified_table(table), sql.SQL(", ").join(map(sql.Identifier, columns))
        )
        cursor.copy_expert(statement.as_string(cursor), stream, size=1024 * 1024)
    return count


def table_summary(cursor, table, date_column):
    aggregate = sql.SQL("COUNT(*), NULL, NULL")
    if date_column is not None:
        aggregate = sql.SQL("COUNT(*), MIN({date}), MAX({date})").format(date=sql.Identifier(date_column))
    cursor.execute(sql.SQL("SELECT {} FROM {}").format(aggregate, qualified_table(table)))
    return cursor.fetchone()


def count_fk_orphans(cursor):
    counts = {}
    for child, child_columns, parent, parent_columns in FOREIGN_KEYS:
        conditions = [
            sql.SQL("c.{} = p.{}").format(sql.Identifier(left), sql.Identifier(right))
            for left, right in zip(child_columns, parent_columns)
        ]
        applicable = sql.SQL(" AND ").join(
            sql.SQL("c.{} IS NOT NULL").format(sql.Identifier(column)) for column in child_columns
        )
        cursor.execute(
            sql.SQL("SELECT COUNT(*) FROM {} c LEFT JOIN {} p ON {} WHERE {} AND p.{} IS NULL").format(
                qualified_table(child), qualified_table(parent), sql.SQL(" AND ").join(conditions),
                applicable, sql.Identifier(parent_columns[0]),
            )
        )
        counts[f"{child}({', '.join(child_columns)}) -> {parent}"] = cursor.fetchone()[0]
    return counts


def count_property_orphans(cursor):
    counts = {}
    for key, table in (("txn_id", "transactions"), ("kyc_id", "kyc_applications")):
        cursor.execute(
            sql.SQL(
                """
                SELECT COUNT(*)
                FROM raw.events e
                LEFT JOIN {target} t
                  ON t.{id} = (e.properties ->> {key})::uuid
                 AND t.user_id = e.user_id
                WHERE e.properties ? {key} AND t.{id} IS NULL
                """
            ).format(target=qualified_table(table), id=sql.Identifier(key), key=sql.Literal(key))
        )
        counts[key] = cursor.fetchone()[0]
    return counts


def load_data(csv_dir=CSV_DIR):
    csv_paths = {table: csv_dir / f"{table}.csv" for table in TABLE_DATES}
    for path in csv_paths.values():
        if not path.is_file():
            raise FileNotFoundError(f"CSV not found: {path.name} in {csv_dir}")

    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    engine = get_engine()
    try:
        with closing(engine.raw_connection()) as connection, connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('finaa'), hashtext('raw_csv_load'))")
            cursor.execute("SET LOCAL TIME ZONE 'UTC'")
            cursor.execute(schema)
            tables = sql.SQL(", ").join(map(qualified_table, TABLE_DATES))
            cursor.execute(sql.SQL("TRUNCATE TABLE {}").format(tables))
            csv_counts = {name: copy_table(cursor, path, name) for name, path in csv_paths.items()}
            summaries = {name: table_summary(cursor, name, date) for name, date in TABLE_DATES.items()}
            mismatches = [name for name, (count, _, _) in summaries.items() if count != csv_counts[name]]
            orphans = count_fk_orphans(cursor)
            property_orphans = count_property_orphans(cursor)
            if mismatches or any(orphans.values()) or any(property_orphans.values()):
                raise ValueError(
                    f"Reconciliation failed. Row-count mismatches: {mismatches}. "
                    f"FK orphans: {orphans}. Event reference orphans: {property_orphans}."
                )
            cursor.execute(sql.SQL("ANALYZE {}").format(tables))
            connection.commit()
    finally:
        engine.dispose()
    return csv_counts, summaries, orphans, property_orphans


def main():
    started = perf_counter()
    try:
        csv_counts, summaries, orphans, property_orphans = load_data()
    except (OSError, ValueError, csv.Error, psycopg2.Error, SQLAlchemyError) as error:
        print(f"Raw load failed: {error}", file=sys.stderr)
        return 1

    print("Committed raw-schema load and reconciliation")
    print("Table | CSV rows | PostgreSQL rows | Date/timestamp column | Minimum | Maximum")
    for name, (count, first, last) in summaries.items():
        print(f"{name} | {csv_counts[name]:,} | {count:,} | {TABLE_DATES[name] or 'n/a'} | "
              f"{first.isoformat() if first else 'n/a'} | {last.isoformat() if last else 'n/a'}")
    print(f"Orphaned foreign keys: {sum(orphans.values())} across {len(orphans)} constraints")
    for key, count in property_orphans.items():
        print(f"Orphaned or wrong-owner event {key} references: {count}")
    print(f"ANALYZE completed for {len(TABLE_DATES)} tables")
    print(f"Elapsed: {perf_counter() - started:.2f} seconds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
