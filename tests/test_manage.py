"""Management contracts exercised against the C TCP server and persistent DB."""

import sqlite3
import time

from api_client import ServerCase


class ManageTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.teacher = self.client(user="teacher")
        self.admin = self.client(user="admin")
        self.student = self.client(user="student1")

    def denied(self, client, command, **data):
        result = client.raw(command, **data)
        self.assertFalse(result["ok"], result)
        return result["error"]["code"]

    def question(self, **overrides):
        topic = self.teacher.call("TOPICS_LIST")["items"][0]["id"]
        data = dict(
            topic_id=topic,
            difficulty="EASY",
            prompt="Which answer is correct?",
            choices={"A": "Alpha", "B": "Beta", "C": "Gamma", "D": "Delta"},
            correct_choice="A",
            explanation="Alpha is the correct option.",
        )
        data.update(overrides)
        return self.teacher.call("QUESTION_CREATE", **data)

    def test_admin_topic_creation_validation_authority_and_audit(self):
        for actor in (self.teacher, self.student):
            self.assertEqual("FORBIDDEN", self.denied(actor, "TOPIC_CREATE", name="Unauthorized topic"))
        for name in ("", "   ", "x" * 121, 123, None):
            self.assertEqual("INVALID_ARGUMENT", self.denied(self.admin, "TOPIC_CREATE", name=name))
        created = self.admin.call("TOPIC_CREATE", name="Checkpoint TCP")
        self.assertEqual("APPROVED", created["status"])
        self.assertEqual("Checkpoint TCP", created["name"])
        self.assertIn(created, self.student.call("TOPICS_LIST")["items"])
        self.assertEqual("CONFLICT", self.denied(self.admin, "TOPIC_CREATE", name="checkpoint tcp"))
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(
                1,
                db.execute(
                    "SELECT COUNT(*) FROM audit WHERE action='TOPIC_CREATE' AND resource_id=?",
                    (created["id"],),
                ).fetchone()[0],
            )

    def classroom(self, **overrides):
        data = dict(name="Network class", description="TCP lesson", privacy="PUBLIC")
        data.update(overrides)
        return self.teacher.call("CLASS_CREATE", **data)

    def homework(self, classes, **overrides):
        now = int(time.time())
        data = dict(
            title="TCP homework",
            class_ids=classes,
            question_count=1,
            duration_seconds=60,
            opens_at=now - 1,
            due_at=now + 600,
        )
        data.update(overrides)
        return self.teacher.call("HOMEWORK_CREATE", **data)

    def test_question_pending_review_and_student_key_secrecy(self):
        question = self.question()
        self.assertEqual("PENDING", question["status"])
        self.assertEqual(
            "FORBIDDEN",
            self.denied(
                self.teacher,
                "QUESTION_REVIEW",
                question_id=question["id"],
                decision="APPROVED",
                comment="Reviewed",
            ),
        )
        self.assertEqual(
            "INVALID_ARGUMENT",
            self.denied(
                self.admin,
                "QUESTION_REVIEW",
                question_id=question["id"],
                decision="approved",
                comment="Reviewed",
            ),
        )
        self.admin.call(
            "QUESTION_REVIEW", question_id=question["id"], decision="APPROVED", comment="Reviewed"
        )
        own = self.teacher.call("QUESTION_LIST", status="APPROVED")["items"]
        self.assertTrue(any(q["id"] == question["id"] and q["correct_choice"] == "A" for q in own))
        result = self.student.raw("QUESTION_LIST")
        if result["ok"]:
            for row in result["data"]["items"]:
                self.assertNotIn("correct_choice", row)
                self.assertNotIn("explanation", row)
        else:
            self.assertEqual("FORBIDDEN", result["error"]["code"])
        self.assertEqual(
            "CONFLICT",
            self.denied(
                self.admin,
                "QUESTION_REVIEW",
                question_id=question["id"],
                decision="REJECTED",
                comment="Too late",
            ),
        )

    def test_rejected_and_revision_questions_cannot_supply_homework(self):
        with sqlite3.connect(self.db_path) as db:
            db.execute("UPDATE questions SET status='REJECTED'")
        classroom = self.classroom()
        for decision in ("REJECTED", "REVISION_REQUIRED"):
            question = self.question()
            self.admin.call(
                "QUESTION_REVIEW",
                question_id=question["id"],
                decision=decision,
                comment="Needs correction",
            )
        now = int(time.time())
        self.assertEqual(
            "INSUFFICIENT_QUESTIONS",
            self.denied(
                self.teacher,
                "HOMEWORK_CREATE",
                title="No approved source",
                class_ids=[classroom["id"]],
                question_count=1,
                duration_seconds=60,
                opens_at=now,
                due_at=now + 600,
            ),
        )
        self.assertEqual([], self.teacher.call("HOMEWORK_LIST")["items"])

    def test_private_and_restricted_membership_and_roster_authority(self):
        private = self.classroom(privacy="PRIVATE")
        self.assertFalse(
            any(row["id"] == private["id"] for row in self.student.call("CLASS_LIST")["items"])
        )
        self.assertEqual(
            "FORBIDDEN", self.denied(self.student, "CLASS_JOIN", class_id=private["id"], code="bad")
        )
        joined = self.student.call("CLASS_JOIN", class_id=private["id"], code=private["code"])
        self.assertEqual("ACTIVE", joined["status"])
        self.assertTrue(all("code" not in row for row in self.student.call("CLASS_LIST")["items"]))
        self.assertEqual("FORBIDDEN", self.denied(self.student, "CLASS_MEMBERS", class_id=private["id"]))
        restricted = self.classroom(privacy="RESTRICTED")
        self.assertEqual("FORBIDDEN", self.denied(self.student, "CLASS_JOIN", class_id=restricted["id"]))
        public = self.classroom(privacy="PUBLIC")
        joined = self.student.call("CLASS_JOIN", class_id=public["id"])
        self.assertEqual("PENDING", joined["status"])
        user_id = self.student.call("WHOAMI")["user"]["id"]
        self.teacher.call("CLASS_APPROVE", class_id=public["id"], user_id=user_id)
        self.teacher.call("CLASS_ADD", class_id=restricted["id"], user_id=user_id)
        members = self.teacher.call("CLASS_MEMBERS", class_id=restricted["id"])["items"]
        self.assertEqual("ACTIVE", next(m["status"] for m in members if m["user_id"] == user_id))

    def test_multi_class_assignment_deduplicates_and_freezes_recipients(self):
        classes = [self.classroom(), self.classroom(name="Second class")]
        for row in classes:
            self.student.call("CLASS_JOIN", class_id=row["id"])
            self.teacher.call(
                "CLASS_APPROVE", class_id=row["id"], user_id=self.student.call("WHOAMI")["user"]["id"]
            )
        assignment = self.homework([row["id"] for row in classes])
        self.assertEqual(1, assignment["recipient_count"])
        listed = self.student.call("HOMEWORK_LIST")["items"]
        row = next(a for a in listed if a["id"] == assignment["assessment_id"])
        self.assertEqual(1, row["quota"])
        self.assertEqual("FIRST", row["grade_policy"])
        self.assertNotIn("correct_choice", str(row))
        results = self.teacher.call("HOMEWORK_RESULTS", assessment_id=assignment["assessment_id"])
        self.assertEqual(1, len(results["items"]))
        self.assertEqual(2, len(results["items"][0]["source_class_ids"]))
        late = self.client(user="student2")
        late_id = late.call("WHOAMI")["user"]["id"]
        self.teacher.call("CLASS_ADD", class_id=classes[0]["id"], user_id=late_id)
        self.assertFalse(
            any(a["id"] == assignment["assessment_id"] for a in late.call("HOMEWORK_LIST")["items"])
        )
        self.assertEqual(
            "FORBIDDEN", self.denied(late, "HOMEWORK_START", assessment_id=assignment["assessment_id"])
        )
        self.assertEqual(
            "FORBIDDEN",
            self.denied(self.student, "HOMEWORK_RESULTS", assessment_id=assignment["assessment_id"]),
        )
        release = self.teacher.call("HOMEWORK_RELEASE", assessment_id=assignment["assessment_id"])
        self.assertIsNotNone(release["released_at"])

    def test_all_target_authority_and_membership_snapshot_are_enforced(self):
        own = self.classroom()
        other_teacher = self.client(user="teacher2")
        foreign = other_teacher.call("CLASS_CREATE", name="Foreign", description="", privacy="PRIVATE")
        now = int(time.time())
        self.assertEqual(
            "FORBIDDEN",
            self.denied(
                self.teacher,
                "HOMEWORK_CREATE",
                title="Forbidden union",
                class_ids=[own["id"], foreign["id"]],
                question_count=1,
                duration_seconds=30,
                opens_at=now,
                due_at=now + 300,
            ),
        )
        self.assertEqual([], self.teacher.call("HOMEWORK_LIST")["items"])
        student_id = self.student.call("WHOAMI")["user"]["id"]
        self.teacher.call("CLASS_ADD", class_id=own["id"], user_id=student_id)
        assigned = self.homework([own["id"], own["id"]])
        self.assertEqual(1, assigned["recipient_count"])
        self.assertEqual(
            "FORBIDDEN",
            self.denied(other_teacher, "HOMEWORK_RELEASE", assessment_id=assigned["assessment_id"]),
        )
        self.assertEqual("FORBIDDEN", self.denied(other_teacher, "CLASS_MEMBERS", class_id=own["id"]))
        with sqlite3.connect(self.db_path) as db:
            db.execute(
                "DELETE FROM class_members WHERE class_id=? AND user_id=?", (own["id"], student_id)
            )
        self.assertTrue(
            any(
                a["id"] == assigned["assessment_id"] for a in self.student.call("HOMEWORK_LIST")["items"]
            )
        )
        with sqlite3.connect(self.db_path) as db:
            db.execute(
                "UPDATE classes SET owner_id=? WHERE id=?",
                (other_teacher.call("WHOAMI")["user"]["id"], own["id"]),
            )
        self.assertEqual(
            "FORBIDDEN",
            self.denied(self.teacher, "HOMEWORK_RESULTS", assessment_id=assigned["assessment_id"]),
        )
        self.assertEqual(
            "FORBIDDEN",
            self.denied(self.teacher, "HOMEWORK_RELEASE", assessment_id=assigned["assessment_id"]),
        )

    def test_representative_grade_and_manual_release_preserve_feedback_gate(self):
        own = self.classroom(privacy="PRIVATE")
        self.student.call("CLASS_JOIN", class_id=own["id"], code=own["code"])
        keys = {
            q["id"]: q["correct_choice"]
            for q in self.teacher.call("QUESTION_LIST", status="APPROVED")["items"]
        }
        for policy, expected in (("FIRST", 0), ("LATEST", 100), ("BEST", 100)):
            with self.subTest(policy=policy):
                assignment = self.homework(
                    [own["id"]], quota=2, grade_policy=policy, release_policy="MANUAL"
                )
                for correct in (False, True):
                    started = self.student.call(
                        "HOMEWORK_START", assessment_id=assignment["assessment_id"]
                    )
                    attempt = self.student.call("ATTEMPT_GET", attempt_id=started["attempt_id"])
                    answers = (
                        {str(q["question_id"]): keys[q["question_id"]] for q in attempt["items"]}
                        if correct
                        else {}
                    )
                    self.student.call(
                        "ATTEMPT_SUBMIT", attempt_id=started["attempt_id"], answers=answers
                    )
                report = self.teacher.call("HOMEWORK_RESULTS", assessment_id=assignment["assessment_id"])
                self.assertEqual(expected, report["items"][0]["representative_grade"]["score"])
                self.assertEqual(2, report["items"][0]["attempts_started"])
                self.assertEqual(1, report["summary"]["valid_grade_count"])
                self.teacher.call("HOMEWORK_RELEASE", assessment_id=assignment["assessment_id"])
                released = self.student.call("ATTEMPT_RESULT", attempt_id=started["attempt_id"])
                self.assertTrue(released["score_visible"])
                self.assertFalse(released["feedback_visible"])
                self.assertNotIn("correct_choice", str(released))

    def test_known_fields_reject_wrong_types_and_invalid_windows(self):
        for overrides in (
            {"difficulty": "easy"},
            {"correct_choice": "E"},
            {"topic_id": True},
            {"choices": ["A", "B", "C", "D"]},
            {"prompt": " "},
            {"explanation": False},
            {"prompt": "x" * 8001},
        ):
            with self.subTest(overrides=overrides):
                self.assertEqual(
                    "INVALID_ARGUMENT",
                    self.denied(
                        self.teacher,
                        "QUESTION_CREATE",
                        **dict(
                            topic_id=1,
                            difficulty="EASY",
                            prompt="Question",
                            choices={"A": "a", "B": "b", "C": "c", "D": "d"},
                            correct_choice="A",
                            explanation="Reason",
                            **{},
                        )
                        | overrides,
                    ),
                )
        classroom = self.classroom()
        for overrides in (
            {"question_count": 1.5},
            {"quota": 0},
            {"release_policy": "IMMEDIATE"},
            {"grade_policy": "best"},
            {"due_at": 1},
            {"class_ids": []},
        ):
            with self.subTest(overrides=overrides):
                now = int(time.time())
                data = dict(
                    title="Invalid assignment",
                    class_ids=[classroom["id"]],
                    question_count=1,
                    duration_seconds=60,
                    opens_at=now,
                    due_at=now + 600,
                )
                data.update(overrides)
                self.assertEqual(
                    "INVALID_ARGUMENT", self.denied(self.teacher, "HOMEWORK_CREATE", **data)
                )
