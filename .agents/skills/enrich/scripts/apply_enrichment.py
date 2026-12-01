#!/usr/bin/env python3
"""Apply enrichment values to one staged attractions table in one transaction.

The shared attractions table is never written.
"""

import argparse
import json
import re
import sqlite3
from pathlib import Path

ENRICHMENT_FIELDS = ("importance", "ave_visiting_time", "topics", "weather_tags")
SCALAR_FIELDS = ("name_en", "opening_hours", "wikidata_id", "description")
CSV_FIELDS = ("source_links",)
VALUE_FIELDS = set(ENRICHMENT_FIELDS) | set(SCALAR_FIELDS) | set(CSV_FIELDS)
ALLOWED_KEYS = VALUE_FIELDS | {"result", "reason"}
WEATHER_TAGS = {"indoor", "covered", "rain_ok", "shade", "outdoor"}
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SHARED_TABLE = "attractions"


def fail(message, **extra):
    print(json.dumps({"status": "error", "error": message, **extra}, ensure_ascii=False))
    raise SystemExit(2)


def has_value(value) -> bool:
    return value is not None and bool(str(value).strip())


def inside_allowed_root(raw: str, *, label: str, allowed_root: Path) -> tuple[Path, str]:
    path = Path(raw).expanduser().resolve()
    try:
        rel = path.relative_to(allowed_root)
    except ValueError:
        fail(f"{label} must be inside allowed root", **{label: str(path), "allowed_root": str(allowed_root)})
    if not path.is_file():
        fail(f"{label} not found", **{label: str(rel)})
    try:
        display = str(path.relative_to(Path.cwd()))
    except ValueError:
        display = str(path)
    return path, display


def as_int(value, field: str, aid: str) -> int:
    if isinstance(value, bool):
        fail("field must be a number", id=aid, field=field, value=value)
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        fail("field must be a number", id=aid, field=field, value=value)


def validate_values(values: dict) -> None:
    if not isinstance(values, dict) or not values:
        fail("values JSON must be a non-empty object")

    for aid, row in values.items():
        if not isinstance(row, dict):
            fail("value must be an object", id=aid)

        unknown = sorted(set(row) - ALLOWED_KEYS)
        if unknown:
            fail("unknown value keys", id=aid, keys=unknown)

        result = str(row.get("result", "enriched")).strip().lower()
        if result == "skip":
            result = "skipped"
        if result not in ("enriched", "skipped"):
            fail("unknown result", id=aid, value=result)
        row["result"] = result

        if result == "skipped":
            if not has_value(row.get("reason")):
                fail("missing skip reason", id=aid)
            extra = sorted(VALUE_FIELDS & set(row))
            if extra:
                fail("skipped entry contains enrichment values", id=aid, fields=extra)
            row["reason"] = str(row["reason"]).strip()
            continue

        missing = [field for field in ENRICHMENT_FIELDS if not has_value(row.get(field))]
        if missing:
            fail("missing enrichment value", id=aid, fields=missing)

        importance = as_int(row["importance"], "importance", aid)
        if importance not in (1, 2, 3):
            fail("importance must be 1, 2 or 3", id=aid, value=importance)

        visiting_time = as_int(row["ave_visiting_time"], "ave_visiting_time", aid)
        if visiting_time <= 0:
            fail("ave_visiting_time must be positive minutes", id=aid, value=visiting_time)

        topics = [topic.strip() for topic in str(row["topics"]).split(",") if topic.strip()]
        if not topics:
            fail("topics must not be empty", id=aid)
        if len(topics) > 5:
            fail("topics must contain at most 5 values", id=aid, count=len(topics))

        tags = [tag.strip() for tag in str(row["weather_tags"]).split(",") if tag.strip()]
        if not tags:
            fail("weather_tags must not be empty", id=aid)
        bad_tags = sorted(set(tags) - WEATHER_TAGS)
        if bad_tags:
            fail("unsupported weather tag", id=aid, tags=bad_tags)

        row["importance"] = importance
        row["ave_visiting_time"] = visiting_time
        row["topics"] = ",".join(topics)
        row["weather_tags"] = ",".join(tags)


def scalar(value) -> str:
    return "" if value is None else str(value).strip()


def merge_csv(old, new) -> str:
    parts = [part.strip() for part in str(old or "").split(",") if part.strip()]
    for part in [part.strip() for part in str(new or "").split(",") if part.strip()]:
        if part not in parts:
            parts.append(part)
    return ",".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="staging SQLite file inside the allowed root")
    parser.add_argument("--table", required=True, help="staging table name")
    parser.add_argument("--values", required=True, help="values JSON file inside the allowed root")
    parser.add_argument("--expected-rows", required=True, type=int, help="needs_enrichment from preflight")
    parser.add_argument("--allowed-root", default="tmp", help="directory where staging artifacts are allowed")
    args = parser.parse_args()

    if not IDENTIFIER.fullmatch(args.table):
        fail("invalid table name", table=args.table)
    if args.table == SHARED_TABLE:
        fail("refusing to write the shared attractions table", table=args.table)
    if args.expected_rows <= 0:
        fail("expected rows must be positive", expected_rows=args.expected_rows)

    allowed_root = Path(args.allowed_root).expanduser().resolve()
    db_path, db_display = inside_allowed_root(args.db, label="db", allowed_root=allowed_root)
    values_path, values_display = inside_allowed_root(args.values, label="values", allowed_root=allowed_root)

    try:
        values = json.loads(values_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        fail("cannot read values JSON", values=values_display, error=str(exc))
    validate_values(values)

    conn = sqlite3.connect(db_path.as_uri() + "?mode=rw", uri=True)
    try:
        conn.execute("BEGIN IMMEDIATE")

        found = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (args.table,)
        ).fetchone()
        if not found:
            fail("table not found", table=args.table)

        columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{args.table}")')}
        needed = {
            "id",
            *ENRICHMENT_FIELDS,
            *SCALAR_FIELDS,
            *CSV_FIELDS,
        }
        missing_columns = sorted(needed - columns)
        if missing_columns:
            fail("missing columns", columns=missing_columns)

        shared_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (SHARED_TABLE,)
        ).fetchone()
        shared_before = None
        if shared_exists:
            shared_before = conn.execute(f'SELECT COUNT(*) FROM "{SHARED_TABLE}"').fetchone()[0]

        empty_tests = " OR ".join(
            f"trim(coalesce(cast({column} AS TEXT), '')) = ''" for column in ENRICHMENT_FIELDS
        )
        total_before = conn.execute(f'SELECT COUNT(*) FROM "{args.table}"').fetchone()[0]
        selected = conn.execute(
            f'''SELECT id, name_en, opening_hours, wikidata_id, description, source_links
                FROM "{args.table}"
                WHERE ({empty_tests})'''
        ).fetchall()

        selected_ids = [str(row[0]) for row in selected]
        if len(selected_ids) != len(set(selected_ids)):
            fail("staging table contains duplicate ids")
        if len(selected_ids) != args.expected_rows:
            fail("row count mismatch", expected_rows=args.expected_rows, selected_rows=len(selected_ids))

        value_ids = set(values)
        missing_ids = sorted(value_ids - set(selected_ids))
        unknown_ids = sorted(set(selected_ids) - value_ids)
        if missing_ids or unknown_ids:
            fail("id mismatch", missing_values_for=missing_ids, unknown_values_for=unknown_ids)

        skipped_ids = {aid for aid, value in values.items() if value["result"] == "skipped"}

        updated = 0
        skipped = 0
        for row in selected:
            original_id, name_en, opening_hours, wikidata_id, description, source_links = row
            aid = str(original_id)
            value = values[aid]
            if value["result"] == "skipped":
                skipped += 1
                continue

            cur = conn.execute(
                f'''UPDATE "{args.table}"
                    SET importance = ?, ave_visiting_time = ?, topics = ?, weather_tags = ?,
                        name_en = ?, opening_hours = ?, wikidata_id = ?, description = ?, source_links = ?
                    WHERE id = ?''',
                (
                    value["importance"],
                    value["ave_visiting_time"],
                    value["topics"],
                    value["weather_tags"],
                    scalar(value.get("name_en")) or scalar(name_en),
                    scalar(value.get("opening_hours")) or scalar(opening_hours),
                    scalar(value.get("wikidata_id")) or scalar(wikidata_id),
                    scalar(value.get("description")) or scalar(description),
                    merge_csv(source_links, scalar(value.get("source_links"))),
                    original_id,
                ),
            )
            updated += cur.rowcount
            if cur.rowcount != 1:
                fail("update affected unexpected row count", id=aid, rows=cur.rowcount)

        total_after = conn.execute(f'SELECT COUNT(*) FROM "{args.table}"').fetchone()[0]
        if total_after != total_before:
            fail("staging row count changed", before=total_before, after=total_after)

        remaining_rows = conn.execute(
            f'''SELECT id FROM "{args.table}"
                WHERE ({empty_tests})'''
        ).fetchall()
        remaining_ids = {str(row[0]) for row in remaining_rows}
        if remaining_ids != skipped_ids:
            fail(
                "post-check failed: incomplete rows do not match skipped entries",
                remaining=sorted(remaining_ids),
                skipped=sorted(skipped_ids),
            )
        remaining = len(remaining_ids)

        shared_after = None
        if shared_exists:
            shared_after = conn.execute(f'SELECT COUNT(*) FROM "{SHARED_TABLE}"').fetchone()[0]
            if shared_after != shared_before:
                fail("shared attractions table changed", before=shared_before, after=shared_after)

        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()

    print(
        json.dumps(
            {
                "status": "ok",
                "db": db_display,
                "table": args.table,
                "updated": updated,
                "skipped": skipped,
                "remaining_incomplete_rows": remaining,
                "shared_attractions_rows": shared_after,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
