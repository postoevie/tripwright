"""Default paths shared by the Tripwright CLI commands.

Kept dependency-free so `main.py` can import them without pulling in the
ingest or snapshot modules.
"""

DEFAULT_DB_PATH = "tmp/attractions.sqlite"
DEFAULT_RUN_DIR = "tmp"
DEFAULT_SNAPSHOT_PATH = "tmp/optimizer_snapshot.json"
DEFAULT_ROUTE_PATH = "tmp/route.json"
