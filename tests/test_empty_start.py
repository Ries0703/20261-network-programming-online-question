"""A fresh server must not silently insert demonstration business records."""

import select
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from api_client import ROOT, SERVER


class EmptyStartupTests(unittest.TestCase):
    def test_startup_creates_schema_without_accounts_or_questions(self):
        with tempfile.TemporaryDirectory() as folder:
            database = str(Path(folder) / "empty.sqlite3")
            process = subprocess.Popen(
                [str(SERVER), "--db", database, "--port", "0"],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            try:
                self.assertTrue(select.select([process.stdout], [], [], 10)[0])
                self.assertTrue(process.stdout.readline().startswith("LISTENING "))
                with sqlite3.connect(database) as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0], 0)
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM topics").fetchone()[0], 0)
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 0)
            finally:
                process.terminate()
                process.communicate(timeout=5)
