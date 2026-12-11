"""Tripwright command line entry point.

Three flows sit behind subcommands:

- `ingest`      - build the attraction catalog from an OSM extract;
- `build-route` - turn a plan request into the day-by-day walking route;
- `show-route`  - render a built route as readable text.

Each command imports its module inside the handler, so a run loads only the
dependencies it needs and `--help` stays fast.
"""

import argparse
import json
from pathlib import Path

from scripts.cli.defaults import (
  DEFAULT_DB_PATH,
  DEFAULT_ROUTE_PATH,
  DEFAULT_RUN_DIR,
  DEFAULT_SNAPSHOT_PATH,
)


def _common_options(parser: argparse.ArgumentParser) -> None:
  parser.add_argument("--db", default=DEFAULT_DB_PATH, help="SQLite database path")


def cmd_ingest(args: argparse.Namespace) -> int:
  from scripts.cli.ingest import populate_db_from_osm

  populate_db_from_osm(
    args.city,
    args.country,
    args.osm_filepath,
    db_path=args.db,
    run_dir=args.run_dir,
    run_id=args.run_id,
  )
  return 0


def cmd_build_route(args: argparse.Namespace) -> int:
  from scripts.cli.route import build_route

  request = json.loads(Path(args.plan_request).read_text())
  build_route(
    args.db,
    request,
    snapshot_path=args.snapshot_out,
    route_path=args.route_out,
  )
  return 0


def cmd_show_route(args: argparse.Namespace) -> int:
  from scripts.cli.show import show_route

  show_route(args.route, args.snapshot)
  return 0


def build_parser() -> argparse.ArgumentParser:
  parser = argparse.ArgumentParser(
    prog="tripwright",
    description="City trip planner: attraction catalog and walking plan input.",
  )
  subparsers = parser.add_subparsers(dest="command", required=True)

  ingest = subparsers.add_parser(
    "ingest",
    help="Build the attraction catalog from an OSM file",
    description="Extract OSM attractions, enrich them and upsert into SQLite.",
  )
  ingest.add_argument("--city", required=True, help="City to ingest from the OSM file")
  ingest.add_argument("--country", required=True, help="Country of the city")
  ingest.add_argument("--osm_filepath", required=True, help="OSM XML file to ingest")
  ingest.add_argument(
    "--run-dir",
    default=DEFAULT_RUN_DIR,
    help="Directory for run artifacts",
  )
  ingest.add_argument(
    "--run-id",
    default=None,
    help="Optional run id; defaults to a timestamp",
  )
  _common_options(ingest)
  ingest.set_defaults(func=cmd_ingest)

  build_route = subparsers.add_parser(
    "build-route",
    help="Build the day-by-day walking route from a plan request",
    description="Validate a plan request, build candidates per date and solve each day's route.",
  )
  build_route.add_argument(
    "--plan-request",
    required=True,
    help="Plan request JSON file",
  )
  build_route.add_argument(
    "--snapshot-out",
    default=DEFAULT_SNAPSHOT_PATH,
    help="Location to write the intermediate optimizer snapshot",
  )
  build_route.add_argument(
    "--route-out",
    default=DEFAULT_ROUTE_PATH,
    help="Location to write the built route",
  )
  _common_options(build_route)
  build_route.set_defaults(func=cmd_build_route)

  show_route = subparsers.add_parser(
    "show-route",
    help="Print a built route with names, opening hours and transfers",
    description="Join the route file with its optimizer snapshot and print it.",
  )
  show_route.add_argument(
    "--route",
    default=DEFAULT_ROUTE_PATH,
    help="Route JSON written by build-route",
  )
  show_route.add_argument(
    "--snapshot",
    default=DEFAULT_SNAPSHOT_PATH,
    help="Snapshot JSON the route was built from",
  )
  show_route.set_defaults(func=cmd_show_route)

  return parser


def cli(argv: list[str] | None = None) -> int:
  """Run the CLI; `argv=None` reads `sys.argv` (tests pass a list)."""
  args = build_parser().parse_args(argv)
  return args.func(args)


if __name__ == "__main__":
  raise SystemExit(cli())
