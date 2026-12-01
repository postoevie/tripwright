"""Fallback defaults for staged attractions, applied after the enrich skill.

The enrich skill owns the four classification columns. This module is only a
guarantee that no staged row keeps an empty required field: it fills empty/NULL
cells with the values in DEFAULTS and never overwrites a value that enrichment
already wrote. It writes one staging table (`staging_<runId>`) and never touches
the shared `attractions` table.
"""

import argparse
import re
import sqlite3

# Fallback values, used only for fields that are empty or NULL.
DEFAULTS = {
    "importance": 1,
    "ave_visiting_time": 30,
    "topics": "culture",
    "weather_tags": "rain_ok",
}

IDENTIFIER = re.compile(r"^[A-Za-z0-9_]+$")


def apply_defaults(conn: sqlite3.Connection, table: str) -> int:
    """Fill empty enrichment fields in `table`; return the number of rows changed.

    `main.populate_db_from_osm()` calls this after the enrich step, so a skipped
    or incomplete row still has usable values. Only empty/NULL cells are set;
    existing values are preserved. The caller owns the transaction and commits.
    """
    if not IDENTIFIER.fullmatch(table):
        raise ValueError(f"invalid table name: {table}")

    # For each field: keep the current value unless it is empty/NULL.
    assignments = ", ".join(
        f"{column} = COALESCE(NULLIF(TRIM(CAST({column} AS TEXT)), ''), ?)"
        for column in DEFAULTS
    )
    empty = " OR ".join(
        f"TRIM(COALESCE(CAST({column} AS TEXT), '')) = ''" for column in DEFAULTS
    )
    cur = conn.execute(
        f'UPDATE "{table}" SET {assignments} WHERE {empty}',
        tuple(DEFAULTS.values()),
    )
    return cur.rowcount


def main():
    """CLI entry point: apply defaults to one staging table in a SQLite file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="SQLite database path")
    parser.add_argument("--table", required=True, help="staging table name")
    args = parser.parse_args()

    with sqlite3.connect(args.db) as conn:
        updated = apply_defaults(conn, args.table)
    print(f"updated rows: {updated}")


if __name__ == "__main__":
    main()
