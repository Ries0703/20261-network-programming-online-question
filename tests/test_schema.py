"""Exercise constraints in the same SQLite schema loaded by db_init()."""

import sqlite3
import unittest
from pathlib import Path


class SchemaChecks(unittest.TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        schema = Path(__file__).resolve().parents[1] / "server" / "app-schema.sql"
        db.executescript(schema.read_text(encoding="utf-8"))
        db.executescript("""
            INSERT INTO users VALUES (1,'teacher','hash','TEACHER',1,900),
                                     (2,'learner','hash','STUDENT',1,900);
            INSERT INTO topics(id,name) VALUES(1,'TCP');
            INSERT INTO questions(id,topic_id,difficulty,prompt,choices_json,correct_choice,creator_id,created_at)
                VALUES(1,1,'EASY','First','{}','B',1,900),(2,1,'HARD','Second','{}','A',1,900);
            INSERT INTO assessments(id,mode,title,owner_id,question_count,status,created_at)
                VALUES(1,'ROOM','Quiz',1,1,'ONGOING',900),(2,'PRACTICE','Review',2,1,'ONGOING',900);
            INSERT INTO room_members VALUES(1,2,950);
            INSERT INTO attempts(id,assessment_id,user_id,ordinal,status,started_at)
                VALUES(11,1,2,1,'ACTIVE',1000),(12,2,2,1,'ACTIVE',1000);
            INSERT INTO attempt_items(attempt_id,question_id,position,prompt,choices_json,correct_choice,explanation,topic_id,difficulty)
                VALUES(11,1,1,'First','{}','B','',1,'EASY'),(12,2,1,'Second','{}','A','',1,'HARD');
        """)

    def reject(self, sql):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(sql)

    def test_foreign_keys_enabled_and_valid(self):
        self.assertEqual(self.db.execute("PRAGMA foreign_keys").fetchone(), (1,))
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_username_is_case_insensitive(self):
        self.reject("UPDATE users SET username='TEACHER' WHERE id=2")

    def test_room_join_is_unique(self):
        self.reject("INSERT INTO room_members VALUES (1,2,960)")

    def test_token_hash_is_unique(self):
        self.db.execute("INSERT INTO sessions(user_id,token_hash,expires_at) VALUES(1,'abc',2000)")
        self.reject("INSERT INTO sessions(user_id,token_hash,expires_at) VALUES(2,'abc',3000)")

    def test_question_from_different_attempt_rejected(self):
        self.reject("INSERT INTO answers VALUES(11,2,'B',1010)")

    def test_only_one_answer_per_item(self):
        self.db.execute("INSERT INTO answers VALUES(11,1,'B',1010)")
        self.reject("INSERT INTO answers VALUES(11,1,'A',1011)")

    def test_invalid_answer_rejected(self):
        self.reject("INSERT INTO answers VALUES(11,1,'Z',1010)")

    def test_active_limit_is_per_assessment(self):
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM attempts WHERE user_id=2 AND status='ACTIVE'"
            ).fetchone(),
            (2,),
        )
        self.reject(
            "INSERT INTO attempts(assessment_id,user_id,ordinal,status,started_at) VALUES(1,2,2,'ACTIVE',1001)"
        )

    def test_reuse_ordinal_after_submit_rejected(self):
        self.db.execute("UPDATE attempts SET status='FINALIZED' WHERE id=11")
        self.reject(
            "INSERT INTO attempts(assessment_id,user_id,ordinal,status,started_at) VALUES(1,2,1,'ACTIVE',1001)"
        )

    def test_blueprint_cannot_outlive_assessment(self):
        self.db.execute(
            "INSERT INTO assessments(id,mode,title,owner_id,question_count,status,created_at) VALUES(3,'ROOM','Quiz',1,1,'WAITING',900)"
        )
        self.db.execute("INSERT INTO selection_rules VALUES(3,'{}')")
        self.db.execute("DELETE FROM assessments WHERE id=3")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM selection_rules").fetchone(), (0,))

    def test_valid_answer_key_required(self):
        self.reject("UPDATE questions SET correct_choice='X' WHERE id=1")

    def test_snapshot_survives_bank_change(self):
        self.db.execute("UPDATE questions SET correct_choice='A', prompt='Edited' WHERE id=1")
        self.assertEqual(
            self.db.execute(
                "SELECT correct_choice,prompt FROM attempt_items WHERE attempt_id=11"
            ).fetchone(),
            ("B", "First"),
        )
