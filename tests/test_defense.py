"""Defense scenarios using real concurrent TCP clients and a temporary SQLite DB."""

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from api_client import ServerCase


class DefenseTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.owner = self.client("teacher")
        self.a, self.b = self.client("student1"), self.client("student2")

    def room(self, capacity=2, duration=60):
        return self.owner.call(
            "ROOM_CREATE",
            title="Defense",
            privacy="PUBLIC",
            question_count=2,
            duration_seconds=duration,
            capacity=capacity,
        )["assessment_id"]

    def test_last_slot_atomic_join_and_retry(self):
        rid = self.room(capacity=1)
        gate = Barrier(2)

        def join(client):
            gate.wait(timeout=4)
            return client.raw("ROOM_JOIN", assessment_id=rid)

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(join, (self.a, self.b)))
        self.assertEqual(sum(r["ok"] for r in replies), 1)
        self.assertEqual(next(r for r in replies if not r["ok"])["error"]["code"], "ROOM_FULL")
        winner = self.a if replies[0]["ok"] else self.b
        winner.call("ROOM_JOIN", assessment_id=rid)
        self.assertEqual(len(self.owner.call("ROOM_DETAIL", assessment_id=rid)["members"]), 1)
        self.owner.call("ROOM_START", assessment_id=rid)
        self.owner.call("ROOM_END", assessment_id=rid)
        rows = self.client("admin").call("AUDIT_LIST")["items"]
        actions = [
            x["action"]
            for x in reversed(rows)
            if x["resource_id"] == rid and x["action"].startswith("ROOM_")
        ]
        self.assertEqual(actions, ["ROOM_CREATE", "ROOM_JOIN", "ROOM_START", "ROOM_END"])

    def test_outage_over_deadline_and_hidden_score(self):
        rid = self.room()
        for client in (self.a, self.b):
            client.call("ROOM_JOIN", assessment_id=rid)
        self.owner.call("ROOM_START", assessment_id=rid)
        aid, bid = [c.call("ROOM_DETAIL", assessment_id=rid)["own_attempt_id"] for c in (self.a, self.b)]
        self.a.call("ATTEMPT_SUBMIT", attempt_id=aid)
        self.assertNotIn("score", self.a.call("ATTEMPT_RESULT", attempt_id=aid)["attempt"])
        qid = self.b.call("ATTEMPT_GET", attempt_id=bid)["items"][0]["question_id"]
        self.b.call("ANSWER_SET", attempt_id=bid, question_id=qid, choice="C")
        self._stop()
        with sqlite3.connect(self.db_path) as db:
            expired = int(time.time()) - 2
            db.execute("UPDATE attempts SET deadline_at=? WHERE assessment_id=?", (expired, rid))
            db.execute("UPDATE assessments SET deadline_at=? WHERE id=?", (expired, rid))
        self._start()
        b = self.client("student2")
        result = b.call("ATTEMPT_RESULT", attempt_id=bid)
        self.assertEqual(result["answers"], [{"question_id": qid, "choice": "C"}])
        self.assertEqual(result["attempt"]["end_reason"], "TIMEOUT")
        self.assertEqual(result["attempt"]["finalized_at"], expired)
        self.assertTrue(result["feedback_visible"])
        self.assertEqual(
            self.client("student1").call("ATTEMPT_RESULT", attempt_id=aid)["attempt"]["end_reason"],
            "MANUAL",
        )
        self.assertEqual(
            b.raw("ANSWER_SET", attempt_id=bid, question_id=qid, choice="A")["error"]["code"],
            "ATTEMPT_CLOSED",
        )

    def test_owner_end_racing_submit_has_one_terminal_event(self):
        rid = self.room()
        self.a.call("ROOM_JOIN", assessment_id=rid)
        self.owner.call("ROOM_START", assessment_id=rid)
        aid = self.a.call("ROOM_DETAIL", assessment_id=rid)["own_attempt_id"]
        gate = Barrier(2)

        def act(fn):
            gate.wait(timeout=4)
            return fn()

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(
                pool.map(
                    act,
                    (
                        lambda: self.owner.call("ROOM_END", assessment_id=rid),
                        lambda: self.a.call("ATTEMPT_SUBMIT", attempt_id=aid),
                    ),
                )
            )
        result = self.a.call("ATTEMPT_SUBMIT", attempt_id=aid)
        self.assertIn(result["attempt"]["end_reason"], ("MANUAL", "OWNER_ENDED"))
        self.assertTrue(result["score_visible"])
        rows = self.a.call("NOTIFICATIONS_LIST")["items"]
        self.assertEqual(sum(x["event"] == "ATTEMPT_FINALIZED" for x in rows), 1)

    def test_multi_topic_and_distribution_all_modes(self):
        with sqlite3.connect(self.db_path) as db:
            db.execute(
                "UPDATE questions SET topic_id=(id%2)+1,difficulty=CASE WHEN id%3=0 THEN 'HARD' ELSE 'EASY' END"
            )
        args = dict(question_count=3, topic_ids=[1, 2], difficulty_counts=dict(EASY=2, MEDIUM=0, HARD=1))

        def check(aid):
            paper = self.a.call("ATTEMPT_GET", attempt_id=aid)["items"]
            self.assertEqual(sorted(x["difficulty"] for x in paper), ["EASY", "EASY", "HARD"])
            self.assertEqual(len({x["question_id"] for x in paper}), 3)
            self.assertTrue(all(x["topic_id"] in (1, 2) for x in paper))

        check(self.a.call("PRACTICE_START", **args)["attempt_id"])
        rid = self.owner.call(
            "ROOM_CREATE", title="Mix", privacy="PUBLIC", capacity=2, duration_seconds=120, **args
        )["id"]
        self.a.call("ROOM_JOIN", assessment_id=rid)
        self.owner.call("ROOM_START", assessment_id=rid)
        check(self.a.call("ROOM_DETAIL", assessment_id=rid)["own_attempt_id"])
        cid = self.owner.call("CLASS_CREATE", name="Mix", privacy="PUBLIC")["id"]
        self.owner.call("CLASS_ADD", class_id=cid, user_id=self.a.call("WHOAMI")["user"]["id"])
        hid = self.owner.call(
            "HOMEWORK_CREATE",
            title="Mix",
            class_ids=[cid],
            duration_seconds=60,
            opens_at=int(time.time()) - 1,
            due_at=int(time.time()) + 300,
            **args,
        )["id"]
        check(self.a.call("HOMEWORK_START", assessment_id=hid)["attempt_id"])
        for bad in (
            dict(topic_ids=[]),
            dict(topic_ids=[9999]),
            dict(difficulty="HARD"),
            dict(question_count=2),
        ):
            self.assertEqual(
                self.a.raw("PRACTICE_START", **{**args, **bad})["error"]["code"], "INVALID_INPUT"
            )
        args["difficulty_counts"] = dict(EASY=1, MEDIUM=1, HARD=1)
        self.assertEqual(self.a.raw("PRACTICE_START", **args)["error"]["code"], "INSUFFICIENT_QUESTIONS")
