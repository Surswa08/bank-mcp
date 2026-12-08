"""Load a JSON dataset into a SQL database (BANK_DATABASE_URL). Works for SQLite, Postgres/RDS, ..."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bankmcp.config import get_settings  # noqa: E402
from bankmcp.repositories.json_repo import JsonRepository  # noqa: E402
from bankmcp.repositories.sql_repo import SqlRepository  # noqa: E402

if __name__ == "__main__":
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--json-path", default=s.json_path)
    ap.add_argument("--database-url", default=s.database_url)
    a = ap.parse_args()
    src, dst = JsonRepository(a.json_path), SqlRepository(a.database_url)
    n = dst.replace_all(src.organization(), src.accounts(), src.transactions())
    print(f"seeded {n} transactions into {dst.describe()}")
