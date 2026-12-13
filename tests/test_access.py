"""Actor boundaries are enforced on actual TCP requests, independently of GUI tabs."""

import sqlite3

from api_client import ServerCase


class ActorBoundaryTests(ServerCase):
    def assert_forbidden(self, client, command, **data):
        reply = client.raw(command, **data)
        self.assertFalse(reply["ok"], (command, reply))
        self.assertEqual(reply["error"]["code"], "FORBIDDEN", (command, reply))

    def test_admin_has_no_teacher_or_learner_use_cases(self):
        admin = self.client(user="admin")
        commands = [
            "PRACTICE_START",
            "PRACTICE_ABANDON",
            "ROOM_CREATE",
            "ROOM_LIST",
            "ROOM_JOIN",
            "ROOM_START",
            "ROOM_END",
            "ROOM_DETAIL",
            "ROOM_RESULTS",
            "HOMEWORK_CREATE",
            "HOMEWORK_LIST",
            "HOMEWORK_START",
            "HOMEWORK_RESULTS",
            "HOMEWORK_RELEASE",
            "CLASS_CREATE",
            "CLASS_LIST",
            "CLASS_JOIN",
            "CLASS_ADD",
            "CLASS_APPROVE",
            "CLASS_MEMBERS",
            "ATTEMPT_GET",
            "ANSWER_SET",
            "ATTEMPT_SUBMIT",
            "ATTEMPT_RESULT",
            "HISTORY",
            "STATISTICS",
            "USERS_LIST",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assert_forbidden(admin, command)
        self.assertIsInstance(admin.call("QUESTION_LIST")["items"], list)

    def test_teacher_organizes_but_does_not_inherit_student_or_admin(self):
        teacher = self.client(user="teacher")
        for command in [
            "PRACTICE_START",
            "PRACTICE_ABANDON",
            "HOMEWORK_START",
            "ROOM_JOIN",
            "ATTEMPT_GET",
            "ANSWER_SET",
            "ATTEMPT_SUBMIT",
            "CLASS_JOIN",
            "QUESTION_REVIEW",
            "ACCOUNTS_LIST",
            "ACCOUNT_ROLE_SET",
            "ACCOUNT_ACTIVE_SET",
            "SYSTEM_STATS",
            "AUDIT_LIST",
        ]:
            with self.subTest(command=command):
                self.assert_forbidden(teacher, command)
        classroom = teacher.call("CLASS_CREATE", name="Actor boundary class", privacy="PUBLIC")
        self.assertGreater(classroom["id"], 0)

    def test_student_cannot_operate_teacher_or_administrator_boundary(self):
        student = self.client(user="student1")
        for command in [
            "QUESTION_CREATE",
            "QUESTION_LIST",
            "QUESTION_REVIEW",
            "CLASS_CREATE",
            "CLASS_ADD",
            "CLASS_APPROVE",
            "CLASS_MEMBERS",
            "HOMEWORK_CREATE",
            "HOMEWORK_RESULTS",
            "HOMEWORK_RELEASE",
            "USERS_LIST",
            "ACCOUNTS_LIST",
            "ACCOUNT_ROLE_SET",
            "ACCOUNT_ACTIVE_SET",
            "SYSTEM_STATS",
            "AUDIT_LIST",
        ]:
            with self.subTest(command=command):
                self.assert_forbidden(student, command)
        start = student.call("PRACTICE_START", question_count=1, duration_seconds=None)
        self.assertGreater(start["attempt_id"], 0)

    def test_promotion_does_not_mix_learner_history_with_teacher_result_boundary(self):
        student = self.client(user="student1")
        start = student.call("PRACTICE_START", question_count=1, duration_seconds=None)
        student.call("ATTEMPT_SUBMIT", attempt_id=start["attempt_id"])
        with sqlite3.connect(self.db_path) as db:
            db.execute("UPDATE users SET role='TEACHER' WHERE username='student1'")
        promoted = self.client(user="student1")
        self.assertEqual(promoted.call("HISTORY")["items"], [])
        self.assertEqual(promoted.call("STATISTICS")["completed_attempts"], 0)
        self.assert_forbidden(promoted, "ATTEMPT_RESULT", attempt_id=start["attempt_id"])

    def test_teacher_room_discovery_is_organization_not_student_participation(self):
        student = self.client(user="student1")
        room = student.call(
            "ROOM_CREATE",
            title="Student personal room",
            question_count=1,
            duration_seconds=30,
            privacy="PUBLIC",
            capacity=2,
        )
        teacher = self.client(user="teacher")
        self.assertFalse(
            any(row["id"] == room["assessment_id"] for row in teacher.call("ROOM_LIST")["items"])
        )
        self.assert_forbidden(teacher, "ROOM_DETAIL", assessment_id=room["assessment_id"])

    def test_room_start_revalidates_student_actor_and_active_account(self):
        teacher = self.client(user="teacher")
        for column, value in [("role", "TEACHER"), ("active", 0)]:
            with self.subTest(column=column):
                with sqlite3.connect(self.db_path) as db:
                    db.execute("UPDATE users SET role='STUDENT',active=1 WHERE username='student2'")
                student = self.client(user="student2")
                room = teacher.call(
                    "ROOM_CREATE",
                    title="Revalidate roster",
                    question_count=1,
                    duration_seconds=30,
                    privacy="PUBLIC",
                    capacity=2,
                )
                student.call("ROOM_JOIN", assessment_id=room["assessment_id"])
                with sqlite3.connect(self.db_path) as db:
                    db.execute(f"UPDATE users SET {column}=? WHERE username='student2'", (value,))
                reply = teacher.raw("ROOM_START", assessment_id=room["assessment_id"])
                self.assertFalse(reply["ok"], reply)
                self.assertEqual(reply["error"]["code"], "INELIGIBLE_MEMBER")
                with sqlite3.connect(self.db_path) as db:
                    self.assertEqual(
                        db.execute(
                            "SELECT count(*) FROM attempts WHERE assessment_id=?",
                            (room["assessment_id"],),
                        ).fetchone()[0],
                        0,
                    )
