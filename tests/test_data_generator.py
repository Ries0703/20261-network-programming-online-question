"""Explicit demo fixtures; run in the development container with libsodium installed."""

import importlib.util
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("demo_generator", ROOT / "tools/generate_demo_data.py")
generator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(generator)


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "demo.sqlite3"

    def generate(self, path=None, **kwargs):
        options = dict(questions=24, students=2, teachers=2, fixtures_only=True, now=1800000000)
        options.update(kwargs)
        return generator.generate_database(path or self.path, **options)

    def test_fixture_ids_passwords_and_question_contract(self):
        self.generate()
        with sqlite3.connect(self.path) as db:
            self.assertEqual(
                db.execute("SELECT id,username FROM users ORDER BY id").fetchall(),
                [(1, "admin"), (2, "teacher"), (3, "teacher2"), (4, "student1"), (5, "student2")],
            )
            for (encoded,) in db.execute("SELECT password_hash FROM users"):
                self.assertTrue(generator.verify_password(encoded, "Demo123!"))
                self.assertFalse(generator.verify_password(encoded, "wrong-password"))
            self.assertEqual(db.execute("SELECT count(*) FROM classes").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM assessments").fetchone()[0], 0)
            rows = db.execute(
                "SELECT prompt,choices_json,correct_choice,explanation,status FROM questions"
            ).fetchall()
            self.assertEqual(len(rows), 24)
            self.assertEqual(len({row[0] for row in rows}), 24)
            for prompt, choices, answer, explanation, status in rows:
                choices = json.loads(choices)
                self.assertEqual(set(choices), set("ABCD"))
                self.assertEqual(len(set(choices.values())), 4)
                self.assertIn(answer, choices)
                self.assertTrue(explanation)
                self.assertEqual(status, "APPROVED")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_refusal_reset_backup_and_invalid_bounds(self):
        self.generate()
        with self.assertRaisesRegex(ValueError, "nonempty"):
            self.generate()
        with self.assertRaises(ValueError):
            self.generate(students=-1, reset=True)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM users").fetchone()[0], 5)
        result = self.generate(reset=True, seed=25)
        self.assertTrue(Path(result["backup"]).exists())
        with sqlite3.connect(result["backup"]) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("SELECT count(*) FROM questions").fetchone()[0], 24)

    def test_seed_reproducibility_and_append(self):
        self.generate(seed=43)
        second = Path(self.tmp.name) / "second.sqlite3"
        self.generate(second, seed=43)

        def questions(path):
            with sqlite3.connect(path) as db:
                return db.execute(
                    "SELECT topic_id,prompt,choices_json,correct_choice FROM questions ORDER BY id"
                ).fetchall()

        self.assertEqual(questions(self.path), questions(second))
        self.generate(second, seed=44, reset=True)
        self.assertNotEqual(questions(self.path), questions(second))
        self.generate(append=True)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM questions").fetchone()[0], 48)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_generation_failure_rolls_back_reset_and_custom_password_is_used(self):
        self.generate(password="UniqueFixturePassword!")
        with sqlite3.connect(self.path) as db:
            original = db.execute("SELECT * FROM users ORDER BY id").fetchall()
            self.assertTrue(generator.verify_password(original[0][2], "UniqueFixturePassword!"))
            self.assertFalse(generator.verify_password(original[0][2], "Demo123!"))
        with patch.object(
            generator, "question_rows", side_effect=ValueError("invalid generated question")
        ):
            with self.assertRaisesRegex(ValueError, "invalid generated question"):
                self.generate(reset=True)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT * FROM users ORDER BY id").fetchall(), original)
            self.assertEqual(db.execute("SELECT count(*) FROM questions").fetchone()[0], 24)

    def test_demo_scores_come_from_frozen_items_and_answers(self):
        self.generate(fixtures_only=False, students=12, questions=60)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            rows = db.execute("""SELECT t.id,t.correct_count,t.valid_count,t.score,
                (SELECT count(*) FROM attempt_items q WHERE q.attempt_id=t.id),
                (SELECT count(*) FROM attempt_items q JOIN answers r USING(attempt_id,question_id)
                 WHERE q.attempt_id=t.id AND q.correct_choice=r.choice)
                FROM attempts t WHERE status='FINALIZED' """).fetchall()
            self.assertGreater(len(rows), 0)
            self.assertEqual(
                db.execute(
                    "SELECT DISTINCT end_reason FROM attempts WHERE status='FINALIZED'"
                ).fetchall(),
                [("MANUAL",)],
            )
            for (payload,) in db.execute(
                "SELECT data_json FROM notifications WHERE event='ATTEMPT_FINALIZED'"
            ):
                self.assertEqual(json.loads(payload)["end_reason"], "MANUAL")
            for identifier, correct, valid, score, actual_valid, actual_correct in rows:
                self.assertEqual((correct, valid), (actual_correct, actual_valid))
                self.assertAlmostEqual(score, 100 * actual_correct / actual_valid)
            self.assertGreater(
                db.execute(
                    "SELECT count(*) FROM assessments WHERE mode='ROOM' AND status='WAITING'"
                ).fetchone()[0],
                0,
            )
            self.assertGreater(db.execute("SELECT count(*) FROM assessment_targets").fetchone()[0], 1)
            self.assertGreater(db.execute("SELECT count(*) FROM notifications").fetchone()[0], 0)
            self.assertEqual(
                db.execute("""SELECT count(*) FROM attempts t JOIN assessments a ON a.id=t.assessment_id
                WHERE t.deadline_at<>min(t.started_at+a.duration_seconds,coalesce(a.due_at,t.started_at+a.duration_seconds))""").fetchone()[
                    0
                ],
                0,
            )
            expected_answers = db.execute(
                "SELECT * FROM answers ORDER BY attempt_id,question_id"
            ).fetchall()
        second = Path(self.tmp.name) / "same-scenarios.sqlite3"
        self.generate(second, fixtures_only=False, students=12, questions=60)
        with sqlite3.connect(second) as db:
            self.assertEqual(
                db.execute("SELECT * FROM answers ORDER BY attempt_id,question_id").fetchall(),
                expected_answers,
            )


if __name__ == "__main__":
    unittest.main()
