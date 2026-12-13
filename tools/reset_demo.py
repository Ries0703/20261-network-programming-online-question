"""Called only after Compose stops the server; keep an integrity-checked backup."""

import datetime
import os
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

base = Path(os.environ["APP_DATA_DIR"]).resolve()
database = base / "testing-app.sqlite3"
if not database.exists():
    print("No existing demo database; the next server start will create the schema.")
else:
    backups = base / "backups"
    backups.mkdir(mode=0o700, exist_ok=True)
    name = (
        "testing-app-"
        + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        + "-"
        + uuid.uuid4().hex[:8]
        + ".sqlite3"
    )
    archive = backups / name
    with closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(archive)) as target:
        source.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup integrity check failed; active database retained")
    archive.chmod(0o600)
    for suffix in ("", "-wal", "-shm"):
        (base / ("testing-app.sqlite3" + suffix)).unlink(missing_ok=True)
    print("Previous demo database archived at " + str(archive))
    print("Run generate_demo_data.py before sign-in to provision new accounts.")
