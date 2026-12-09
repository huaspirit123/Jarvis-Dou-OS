#!/usr/bin/env python3
"""Create a consistent online SQLite backup snapshot of Jarvis-Dou OS."""
import glob
import os
import sqlite3
import sys
from datetime import datetime, timezone

def _resolve_default_db() -> str:
    env_db = os.environ.get("JVD_OS_DB") or os.environ.get("AGY_HUB_DB")
    if env_db:
        return env_db
    for cand in ("./data/hub.db", "/var/lib/jarvis-dou-os/hub.db", "/var/lib/agy-sync-hub/hub.db"):
        if os.path.exists(cand):
            return cand
    return "./data/hub.db"


DB_PATH = _resolve_default_db()
BACKUP_DIR = os.environ.get(
    "JVD_OS_BACKUP_DIR",
    os.environ.get("AGY_HUB_BACKUP_DIR", os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "backups")),
)
KEEP_COUNT = 20


def main() -> None:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    if not os.path.exists(DB_PATH):
        print(f"DB not found: {DB_PATH}", file=sys.stderr)
        sys.exit(1)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    tmp_path = os.path.join(BACKUP_DIR, f".hub-{ts}.db.tmp")
    snap_path = os.path.join(BACKUP_DIR, f"hub-{ts}.db")
    latest_path = os.path.join(BACKUP_DIR, "hub-latest.db")

    src = sqlite3.connect(DB_PATH, timeout=15.0)
    dst = sqlite3.connect(tmp_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    os.replace(tmp_path, snap_path)

    tmp_latest = os.path.join(BACKUP_DIR, ".hub-latest.db.tmp")
    s2 = sqlite3.connect(snap_path)
    d2 = sqlite3.connect(tmp_latest)
    try:
        s2.backup(d2)
    finally:
        d2.close()
        s2.close()
    os.replace(tmp_latest, latest_path)

    for old in sorted(glob.glob(os.path.join(BACKUP_DIR, "hub-2*.db")))[:-KEEP_COUNT]:
        try:
            os.remove(old)
        except OSError:
            pass
    print(latest_path)


if __name__ == "__main__":
    main()
