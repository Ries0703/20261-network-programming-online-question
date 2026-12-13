"""Exercise the shared question selector through the real TCP server."""

import sqlite3
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from api_client import ServerCase

LEVELS = ("EASY", "MEDIUM", "HARD")
RANDOM = dict(mode="RANDOM", topic_ids=[1, 2], difficulties=["EASY", "HARD"], question_count=5)
BALANCED = dict(
    mode="BALANCED",
    topic_ids=[1, 2, 3],
    question_count=20,
    difficulty_percent=dict(EASY=40, MEDIUM=40, HARD=20),
)


def row(topic, easy=0, medium=0, hard=0):
    return dict(topic_id=topic, easy=easy, medium=medium, hard=hard)


def custom(*rows):
    return dict(mode="CUSTOM", blueprint=list(rows))


def cells(rows):
    return Counter(
        {(r["topic_id"], level): r[level.lower()] for r in rows for level in LEVELS if r[level.lower()]}
    )


class BlueprintTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.teacher = self.client("teacher")
        self.student = self.client("student1")
        self.stock((3, 3, 2), (3, 3, 2), (3, 3, 2))

    def stock(self, *rows):
        # Only the specified cells are approved. Other rows remain as distractors.
        pairs = [
            (topic, level)
            for topic, counts in enumerate(rows, 1)
            for level, count in zip(LEVELS, counts)
            for _ in range(count)
        ]
        with sqlite3.connect(self.db_path) as db:
            db.execute("UPDATE questions SET status='PENDING'")
            db.executemany(
                "UPDATE questions SET topic_id=?,difficulty=?,status='APPROVED' WHERE id=?",
                [(topic, level, i) for i, (topic, level) in enumerate(pairs, 1)],
            )
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM questions WHERE status='APPROVED'").fetchone()[0],
                len(pairs),
            )

    def error(self, client, command, code, **data):
        reply = client.raw(command, **data)
        self.assertFalse(reply["ok"], reply)
        self.assertEqual(reply["error"]["code"], code, reply)
        return reply["error"]

    def room(self, owner, selection):
        return owner.call(
            "ROOM_CREATE",
            selection=selection,
            title="Blueprint",
            privacy="PUBLIC",
            capacity=2,
            duration_seconds=300,
        )["assessment_id"]

    def paper(self, client, attempt, rows=None):
        items = client.call("ATTEMPT_GET", attempt_id=attempt)["items"]
        self.assertEqual(len({q["question_id"] for q in items}), len(items))
        for item in items:
            self.assertFalse({"correct_choice", "explanation"} & item.keys())
        if rows is not None:
            self.assertEqual(Counter((q["topic_id"], q["difficulty"]) for q in items), cells(rows))
        return items

    def assert_metadata(self, value):
        if isinstance(value, dict):
            self.assertFalse(
                {
                    "prompt",
                    "question_id",
                    "question_ids",
                    "choices",
                    "choices_json",
                    "correct_choice",
                    "explanation",
                }
                & value.keys()
            )
            for item in value.values():
                self.assert_metadata(item)
        elif isinstance(value, list):
            for item in value:
                self.assert_metadata(item)

    def test_permissions_and_approved_stats(self):
        guest, admin = self.client(), self.client("admin")
        self.error(guest, "QUESTION_POOL_STATS", "UNAUTHENTICATED")
        self.error(guest, "BLUEPRINT_PREVIEW", "UNAUTHENTICATED", **RANDOM)
        self.error(admin, "BLUEPRINT_PREVIEW", "FORBIDDEN", **RANDOM)
        with sqlite3.connect(self.db_path) as db:
            db.execute("UPDATE questions SET status='REJECTED' WHERE id=1")
            db.execute("UPDATE topics SET status='PENDING' WHERE id=3")
        for client in (self.student, self.teacher, admin):
            stats = client.call("QUESTION_POOL_STATS")
            self.assert_metadata(stats)
            self.assertCountEqual(
                stats["items"],
                [
                    dict(row(1, 2, 3, 2), name="Networking", total=7),
                    dict(row(2, 3, 3, 2), name="C programming", total=8),
                ],
            )
        for client in (self.student, self.teacher):
            preview = client.call("BLUEPRINT_PREVIEW", **RANDOM)
            self.assert_metadata(preview)
            self.assertEqual(preview["mode"], "RANDOM")
            self.assertEqual(preview["question_count"], 5)

    def test_random_draws_without_replacement(self):
        draws = set()
        for _ in range(100):
            aid = self.student.call("PRACTICE_START", selection=RANDOM, duration_seconds=None)[
                "attempt_id"
            ]
            paper = self.paper(self.student, aid)
            self.assertEqual(len(paper), 5)
            for item in paper:
                self.assertIn(item["topic_id"], RANDOM["topic_ids"])
                self.assertIn(item["difficulty"], RANDOM["difficulties"])
            draws.add(frozenset(q["question_id"] for q in paper))
            self.student.call("PRACTICE_ABANDON", attempt_id=aid)
        self.assertGreater(len(draws), 1)

    def test_balanced_rounding_capacity_and_preview_reuse(self):
        for count, totals, per_topic in [(20, (8, 8, 4), [6, 7, 7]), (7, (3, 3, 1), [2, 2, 3])]:
            plan = self.teacher.call("BLUEPRINT_PREVIEW", **dict(BALANCED, question_count=count))
            self.assert_metadata(plan)
            self.assertEqual(plan["mode"], "BALANCED")
            self.assertEqual(plan["question_count"], count)
            rows = plan["blueprint"]
            self.assertCountEqual([r["topic_id"] for r in rows], [1, 2, 3])
            self.assertEqual(tuple(sum(r[k.lower()] for r in rows) for k in LEVELS), totals)
            self.assertEqual(sorted(sum(r[k.lower()] for k in LEVELS) for r in rows), per_topic)
            aid = self.student.call("PRACTICE_START", selection=plan, duration_seconds=None)[
                "attempt_id"
            ]
            self.paper(self.student, aid, rows)
            self.student.call("PRACTICE_ABANDON", attempt_id=aid)

        # Topic 1 must leave easy questions to topic 2 to cover all three topics.
        self.stock((3, 5, 0), (1, 0, 0), (5, 0, 1))
        plan = self.student.call("BLUEPRINT_PREVIEW", **dict(BALANCED, question_count=7))
        self.assertEqual(
            cells(plan["blueprint"]), cells([row(1, medium=3), row(2, 1), row(3, 2, hard=1)])
        )

    def test_invalid_selections_do_not_create_assessments(self):
        invalid = [
            dict(mode="OTHER"),
            dict(RANDOM, topic_ids=[1, 1]),
            dict(RANDOM, question_count=101),
            dict(RANDOM, difficulties=["UNKNOWN"]),
            dict(BALANCED, question_count=2),
            dict(BALANCED, difficulty_percent=dict(EASY=40, MEDIUM=39, HARD=20)),
            custom(),
            custom(row(1)),
            custom(row(1, 1), row(1, 2)),
            custom(row(1, -1, 2)),
            custom(row(1, 1.5)),
            custom(row(1, True)),
            custom(row(1, 101)),
        ]
        for selection in invalid:
            with self.subTest(selection=selection):
                self.error(self.student, "BLUEPRINT_PREVIEW", "INVALID_SELECTION", **selection)
                self.error(self.student, "PRACTICE_START", "INVALID_SELECTION", selection=selection)
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM assessments").fetchone()[0], 0)

    def test_shortages_and_atomic_room_repair(self):
        original = custom(row(1, 3), row(2, hard=2))
        rid = self.room(self.teacher, original)
        self.student.call("ROOM_JOIN", assessment_id=rid)
        with sqlite3.connect(self.db_path) as db:
            db.execute("UPDATE questions SET status='PENDING' WHERE id IN (1,15)")
        for actor, command, data in [
            (self.teacher, "BLUEPRINT_PREVIEW", original),
            (self.student, "PRACTICE_START", dict(selection=original)),
            (self.teacher, "ROOM_START", dict(assessment_id=rid)),
            (self.teacher, "ROOM_UPDATE_BLUEPRINT", dict(assessment_id=rid, selection=original)),
        ]:
            error = self.error(actor, command, "INSUFFICIENT_QUESTIONS", **data)
            self.assert_metadata(error)
            self.assertCountEqual(
                error["details"],
                [
                    dict(topic_id=1, difficulty="EASY", requested=3, available=2, missing=1),
                    dict(topic_id=2, difficulty="HARD", requested=2, available=1, missing=1),
                ],
            )
        detail = self.teacher.call("ROOM_DETAIL", assessment_id=rid)
        self.assertEqual(detail["status"], "WAITING")
        self.assertEqual(detail["selection"]["blueprint"], original["blueprint"])
        with sqlite3.connect(self.db_path) as db:
            for table in ("attempts", "attempt_items"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
        repaired = custom(row(1, 2), row(2, hard=1))
        self.teacher.call("ROOM_UPDATE_BLUEPRINT", assessment_id=rid, selection=repaired)
        self.teacher.call("ROOM_START", assessment_id=rid)
        aid = self.student.call("ROOM_DETAIL", assessment_id=rid)["own_attempt_id"]
        self.paper(self.student, aid, repaired["blueprint"])

    def test_student_room_keeps_confirmed_cells_when_another_plan_is_feasible(self):
        plan = self.student.call("BLUEPRINT_PREVIEW", **dict(BALANCED, question_count=7))
        rid = self.room(self.student, plan)
        self.client("student2").call("ROOM_JOIN", assessment_id=rid)
        # A fresh preview can move the single hard question to a different topic.
        # Starting the room must still honor the plan the owner confirmed.
        topic = next(r["topic_id"] for r in plan["blueprint"] if r["hard"])
        with sqlite3.connect(self.db_path) as db:
            db.execute(
                "UPDATE questions SET status='PENDING' WHERE topic_id=? AND difficulty='HARD'", (topic,)
            )
        error = self.error(self.student, "ROOM_START", "INSUFFICIENT_QUESTIONS", assessment_id=rid)
        self.assertEqual(
            error["details"],
            [dict(topic_id=topic, difficulty="HARD", requested=1, available=0, missing=1)],
        )
        revised = self.student.call("BLUEPRINT_PREVIEW", **dict(BALANCED, question_count=7))
        self.assertNotEqual(plan["blueprint"], revised["blueprint"])
        self.student.call("ROOM_UPDATE_BLUEPRINT", assessment_id=rid, selection=revised)
        self.student.call("ROOM_START", assessment_id=rid)
        self.student.call("ROOM_END", assessment_id=rid)
        self.error(
            self.student, "ROOM_UPDATE_BLUEPRINT", "INVALID_STATE", assessment_id=rid, selection=RANDOM
        )

    def test_room_owner_edit_restart_and_shared_immutable_paper(self):
        rid = self.room(self.teacher, RANDOM)
        other = self.client("student2")
        for client in (self.student, other):
            client.call("ROOM_JOIN", assessment_id=rid)
        plan = self.teacher.call("BLUEPRINT_PREVIEW", **BALANCED)
        changes = dict(assessment_id=rid, selection=plan)
        for client in (self.student, self.client("teacher2"), self.client("admin")):
            self.error(client, "ROOM_UPDATE_BLUEPRINT", "FORBIDDEN", **changes)
        self.teacher.call("ROOM_UPDATE_BLUEPRINT", **changes)
        self.restart()
        teacher, first, second = (self.client(name) for name in ("teacher", "student1", "student2"))
        detail = teacher.call("ROOM_DETAIL", assessment_id=rid)
        self.assert_metadata(detail)
        self.assertEqual(detail["selection"], plan)
        self.assertEqual(detail["room"]["question_count"], 20)
        teacher.call("ROOM_START", assessment_id=rid)
        self.error(
            teacher, "ROOM_UPDATE_BLUEPRINT", "INVALID_STATE", assessment_id=rid, selection=RANDOM
        )
        self.error(teacher, "ROOM_START", "INVALID_STATE", assessment_id=rid)
        a, b = [c.call("ROOM_DETAIL", assessment_id=rid)["own_attempt_id"] for c in (first, second)]
        self.assertNotEqual(a, b)
        paper = self.paper(first, a, plan["blueprint"])
        self.assertEqual(self.paper(second, b), paper)
        with sqlite3.connect(self.db_path) as db:
            db.execute("UPDATE questions SET prompt='Changed',status='PENDING'")
        self.restart()
        self.assertEqual(self.paper(self.client("student1"), a), paper)
        self.assertEqual(self.paper(self.client("student2"), b), paper)

    def test_concurrent_room_starts_keep_plans_separate(self):
        # A second login revokes the first, so race independent owners with one shared learner.
        owners = [self.teacher, self.client("teacher2")]
        plans = [custom(row(1, 1, 2)), custom(row(2, hard=2))]
        rooms = [self.room(owner, plan) for owner, plan in zip(owners, plans)]
        for rid in rooms:
            self.student.call("ROOM_JOIN", assessment_id=rid)
        gate = Barrier(2)

        def start(owner, rid):
            gate.wait(timeout=4)
            owner.call("ROOM_START", assessment_id=rid)

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(start, owners, rooms))
        for rid, plan in zip(rooms, plans):
            aid = self.student.call("ROOM_DETAIL", assessment_id=rid)["own_attempt_id"]
            self.paper(self.student, aid, plan["blueprint"])

    def test_homework_revalidates_before_consuming_quota(self):
        cid = self.teacher.call("CLASS_CREATE", name="Matrix", privacy="PUBLIC")["id"]
        uid = self.student.call("WHOAMI")["user"]["id"]
        self.teacher.call("CLASS_ADD", class_id=cid, user_id=uid)
        now = int(time.time())
        plan = custom(row(1, 3), row(2, medium=1), row(3, hard=2))
        hid = self.teacher.call(
            "HOMEWORK_CREATE",
            class_ids=[cid],
            title="Matrix",
            opens_at=now - 1,
            due_at=now + 600,
            duration_seconds=300,
            quota=1,
            selection=plan,
        )["id"]
        with sqlite3.connect(self.db_path) as db:
            db.execute("UPDATE questions SET status='PENDING' WHERE id=1")
        error = self.error(self.student, "HOMEWORK_START", "INSUFFICIENT_QUESTIONS", assessment_id=hid)
        self.assertEqual(
            error["details"], [dict(topic_id=1, difficulty="EASY", requested=3, available=2, missing=1)]
        )
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)
            db.execute("UPDATE questions SET status='APPROVED' WHERE id=1")
        aid = self.student.call("HOMEWORK_START", assessment_id=hid)["attempt_id"]
        self.paper(self.student, aid, plan["blueprint"])

    def test_start_racing_deactivation_commits_only_complete_papers(self):
        plan = custom(row(1, easy=3))
        rid = self.room(self.teacher, plan)
        admin = self.client("admin")
        self.student.call("ROOM_JOIN", assessment_id=rid)
        gate = Barrier(2)

        def race(client, cmd, **data):
            gate.wait(timeout=5)
            return client.raw(cmd, **data)

        with ThreadPoolExecutor(max_workers=2) as pool:
            start = pool.submit(race, self.teacher, "ROOM_START", assessment_id=rid)
            remove = pool.submit(race, admin, "QUESTION_DEACTIVATE", question_id=1)
            self.assertTrue(remove.result()["ok"])
            response = start.result()
        detail = self.student.call("ROOM_DETAIL", assessment_id=rid)
        if response["ok"]:
            self.assertEqual(detail["status"], "ONGOING")
            self.paper(self.student, detail["own_attempt_id"], plan["blueprint"])
        else:
            self.assertEqual(response["error"]["code"], "INSUFFICIENT_QUESTIONS")
            self.assertEqual(detail["status"], "WAITING")
            self.assertIsNone(detail["own_attempt_id"])
