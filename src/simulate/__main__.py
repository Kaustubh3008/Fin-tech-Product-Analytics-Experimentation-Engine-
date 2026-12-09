"""Run with python -m src.simulate from the project root."""

import argparse
from pathlib import Path
from time import perf_counter

from . import params
from .generator import generate


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic UPI platform CSVs.")
    parser.add_argument("--output", type=Path, default=Path("data/raw"))
    parser.add_argument("--users", type=int, default=params.USER_COUNT)
    parser.add_argument("--seed", type=int, default=params.SEED)
    parser.add_argument("--chunk-users", type=int, default=params.CHUNK_USERS,
                        help="Number of installation histories buffered per write batch.")
    args = parser.parse_args()
    if min(args.users, args.chunk_users) < 1:
        parser.error("--users and --chunk-users must be positive")
    started = perf_counter()
    counts = generate(args.output, args.users, args.seed, args.chunk_users)
    print(f"Synthetic data written to {args.output} with seed {args.seed}")
    for table, count in counts.items():
        print(f"{table}.csv: {count:,} rows")
    print(f"Elapsed: {perf_counter() - started:.2f} seconds")


if __name__ == "__main__":
    main()
