#!/usr/bin/env python3
"""Preflight check: return staged rows whose enrichment fields are empty."""

import argparse
import json
import re
import sqlite3
from pathlib import Path

ENRICHMENT_FIELDS = ("importance", "ave_visiting_time", "topics", "weather_tags")
INPUT_FIELDS = (
    "id", "name", "name_en", "description", "tourism_tag",
    "opening_hours", "city", "country",
)
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def fail(message, **extra):
    print(json.dumps({"status": "error", "error": message, **extra}, ensure_ascii=False))
    raise SystemExit(2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="staging SQLite file inside the allowed root")
    parser.add_argument("--table", required=True, help="staging table name")
    parser.add_argument("--allowed-root", default="tmp", help="directory where staging artifacts are allowed")
    args = parser.parse_args()

    if not IDENTIFIER.fullmatch(args.table):
        fail("invalid table name", table=args.table)

    db_path = Path(args.db).expanduser().resolve()
    allowed_root = Path(args.allowed_root).expanduser().resolve()
    try:
        db_path.relative_to(allowed_root)
    except ValueError:
        fail("staging DB must be inside allowed root", db=str(db_path), allowed_root=str(allowed_root))
    if not db_path.is_file():
        fail("staging DB not found", db=str(db_path))

    conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        found = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (args.table,)
        ).fetchone()
        if not found:
            fail("table not found", table=args.table)

        columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{args.table}")')}
        missing = [
            column for column in (*INPUT_FIELDS, *ENRICHMENT_FIELDS) if column not in columns
        ]
        if missing:
            fail("missing columns", columns=missing)

        empty_tests = " OR ".join(
            f"trim(coalesce(cast({column} AS TEXT), '')) = ''" for column in ENRICHMENT_FIELDS
        )
        total = conn.execute(f'SELECT COUNT(*) FROM "{args.table}"').fetchone()[0]
        input_columns = ", ".join(INPUT_FIELDS)
        rows = conn.execute(
            f'SELECT {input_columns} FROM "{args.table}" WHERE {empty_tests}'
        ).fetchall()
    finally:
        conn.close()

    try:
        db_display = str(db_path.relative_to(Path.cwd()))
    except ValueError:
        db_display = str(db_path)

    selected = [dict(row) for row in rows]
    if total == 0:
        action = "halt"
    elif selected:
        action = "run"
    else:
        action = "skip"

    print(
        json.dumps(
            {
                "status": "ok",
                "db": db_display,
                "table": args.table,
                "action": action,
                "needs_enrichment": len(selected),
                "rows": selected,
            },
            ensure_ascii=False,
            default=str,
        )
    )


if __name__ == "__main__":
    main()
