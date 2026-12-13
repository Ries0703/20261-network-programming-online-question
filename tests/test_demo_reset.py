import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


class DemoResetTests(unittest.TestCase):
    def test_reset_archives_complete_database_before_removing_active_file(self):
        script = Path(__file__).resolve().parents[1] / "tools/reset_demo.py"
        self.assertTrue(script.exists(), "Safe demo reset utility not implemented")
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "testing-app.sqlite3"
            with closing(sqlite3.connect(database)) as db:
                db.execute("CREATE TABLE saved_work(answer TEXT)")
                db.execute("INSERT INTO saved_work VALUES('B')")
                db.commit()
            env = dict(os.environ, APP_DATA_DIR=directory)
            result = subprocess.run(
                [sys.executable, str(script)], env=env, text=True, capture_output=True
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(database.exists())
            backups = list((Path(directory) / "backups").glob("*.sqlite3"))
            self.assertEqual(len(backups), 1)
            with closing(sqlite3.connect(backups[0])) as backup:
                self.assertEqual(backup.execute("SELECT answer FROM saved_work").fetchone()[0], "B")
