#!/usr/bin/env python3
"""Daily SQLite backup, keep last 14."""
import os
import sqlite3
import time
from pathlib import Path

base = Path(__file__).resolve().parent
data = Path(os.environ.get("DATA_DIR", base / "data"))
backups = data / "backups"
backups.mkdir(parents=True, exist_ok=True)
src = sqlite3.connect(data / "karthikeyaa.db")
dst_path = backups / f"karthikeyaa-{time.strftime('%Y%m%d-%H%M%S')}.db"
dst = sqlite3.connect(dst_path)
src.backup(dst)
dst.close()
src.close()
for old in sorted(backups.glob("karthikeyaa-*.db"))[:-14]:
    old.unlink()
print("backup", dst_path)
