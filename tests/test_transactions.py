import sqlite3

from api_client import ServerCase


class TransactionTests(ServerCase):
    def test_scoring_write_failure_rolls_back_entire_submission(self):
        client = self.client(user="student1")
        started = client.call("PRACTICE_START", question_count=1, duration_seconds=None)
        attempt_id = started["attempt_id"]
        question = client.call("ATTEMPT_GET", attempt_id=attempt_id)["items"][0]
        client.call("ANSWER_SET", attempt_id=attempt_id, question_id=question["question_id"], choice="A")
        with sqlite3.connect(self.db_path) as db:
            db.execute(
                "CREATE TRIGGER reject_score BEFORE UPDATE OF score ON attempts BEGIN SELECT RAISE(ABORT,'test scoring write failure'); END"
            )
        failed = client.raw("ATTEMPT_SUBMIT", attempt_id=attempt_id)
        self.assertFalse(
            failed["ok"], "A scoring storage error must not acknowledge successful submission"
        )
        with sqlite3.connect(self.db_path) as db:
            state = db.execute("SELECT status,score FROM attempts WHERE id=?", (attempt_id,)).fetchone()
            db.execute("DROP TRIGGER reject_score")
        self.assertEqual(state, ("ACTIVE", None))
        submitted = client.call("ATTEMPT_SUBMIT", attempt_id=attempt_id)
        self.assertEqual(submitted["attempt"]["status"], "FINALIZED")
