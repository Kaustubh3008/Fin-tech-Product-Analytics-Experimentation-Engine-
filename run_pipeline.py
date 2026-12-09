"""Rebuild FINAA's simulated datasets, analytics, and Power BI exports."""

import argparse
import subprocess
import sys
from contextlib import closing

from src.config import PROJECT_ROOT
from src.db import get_engine

STAGES = (
    ("simulate", "src.simulate"),
    ("load", "src.load_data"),
    ("views", None),
    ("sql", "src.analysis.export_funnel_cohort"),
    ("experiments", "src.experiments.run"),
    ("reliability", "src.analysis.reliability"),
    ("exports", "src.export_powerbi"),
)


def build_views():
    engine = get_engine()
    try:
        with closing(engine.raw_connection()) as connection, connection.cursor() as cursor:
            for name in ("02_metrics_definitions.sql", "04_reliability.sql"):
                script = PROJECT_ROOT / "sql" / name
                cursor.execute(script.read_text(encoding="utf-8"))
                connection.commit()
                print(f"Applied sql/{name}", flush=True)
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=[stage for stage, _ in STAGES], help="Run one stage with its prerequisites in place.")
    target = parser.parse_args().stage
    for stage, module in STAGES:
        if target is not None and stage != target:
            continue
        print(f"\n=== {stage} ===", flush=True)
        try:
            if module is None:
                build_views()
            else:
                subprocess.run([sys.executable, "-u", "-m", module], cwd=PROJECT_ROOT, check=True)
        except Exception as error:
            print(f"Pipeline failed at {stage}: {error}", file=sys.stderr, flush=True)
            raise
        print(f"Completed {stage}", flush=True)
    print("\nPipeline finished." if target is None else f"Stage {target} finished.", flush=True)


if __name__ == "__main__":
    main()
