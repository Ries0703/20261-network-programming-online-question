"""Admin use cases through the real C TCP server, with persistent-row checks."""

import json
import sqlite3

from api_client import ServerCase


class AdminTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.admin = self.client(user="admin")
        self.student = self.client(user="student1")
        self.teacher = self.client(user="teacher")
        self.student_id = self.student.call("WHOAMI")["user"]["id"]
        self.teacher_id = self.teacher.call("WHOAMI")["user"]["id"]
        self.admin_id = self.admin.call("WHOAMI")["user"]["id"]

    def sql(self, query, parameters=()):
        with sqlite3.connect(self.db_path) as db:
            return db.execute(query, parameters).fetchall()

    def denied(self, client, command, code, **data):
        result = client.raw(command, **data)
        self.assertFalse(result["ok"], result)
        self.assertEqual(code, result["error"]["code"], result)

    def test_accounts_list_is_operational_projection_without_secrets(self):
        self.teacher.call("CLASS_CREATE", name="Owned class", privacy="PUBLIC")
        self.teacher.call(
            "ROOM_CREATE",
            title="Owned room",
            question_count=1,
            duration_seconds=60,
            privacy="PUBLIC",
            capacity=2,
        )
        self.student.call("PRACTICE_START", question_count=1, duration_seconds=None)
        rows = self.admin.call("ACCOUNTS_LIST")["items"]
        self.assertEqual(len(self.sql("SELECT id FROM users")), len(rows))
        fields = {
            "id",
            "username",
            "role",
            "active",
            "created_at",
            "owned_classes",
            "owned_assessments",
            "active_attempts",
        }
        for row in rows:
            self.assertEqual(fields, set(row))
            self.assertEqual(
                self.sql("SELECT count(*) FROM classes WHERE owner_id=?", (row["id"],))[0][0],
                row["owned_classes"],
            )
            self.assertEqual(
                self.sql(
                    "SELECT count(*) FROM assessments WHERE owner_id=? AND mode IN('HOMEWORK','ROOM')",
                    (row["id"],),
                )[0][0],
                row["owned_assessments"],
            )
            self.assertEqual(
                self.sql(
                    "SELECT count(*) FROM attempts WHERE user_id=? AND status='ACTIVE'", (row["id"],)
                )[0][0],
                row["active_attempts"],
            )
        self.assertNotIn("password", json.dumps(rows).lower())
        self.assertNotIn("token", json.dumps(rows).lower())

    def test_all_admin_commands_reject_other_actors(self):
        for actor in (self.student, self.teacher):
            for command in (
                "ACCOUNTS_LIST",
                "SYSTEM_STATS",
                "AUDIT_LIST",
                "ACCOUNT_ROLE_SET",
                "ACCOUNT_ACTIVE_SET",
            ):
                with self.subTest(actor=actor, command=command):
                    self.denied(
                        actor,
                        command,
                        "FORBIDDEN",
                        user_id=self.student_id,
                        role="TEACHER",
                        active=False,
                        reason="Review",
                    )

    def test_role_change_revokes_session_audits_notifies_and_is_idempotent(self):
        result = self.admin.call(
            "ACCOUNT_ROLE_SET", user_id=self.student_id, role="TEACHER", reason="Promoted after review"
        )
        self.assertEqual(dict(id=self.student_id, role="TEACHER", active=True, changed=True), result)
        self.denied(self.student, "WHOAMI", "UNAUTHENTICATED")
        fresh = self.client(user="student1")
        self.assertEqual("TEACHER", fresh.call("WHOAMI")["user"]["role"])
        unchanged = self.admin.call(
            "ACCOUNT_ROLE_SET", user_id=self.student_id, role="TEACHER", reason="Already promoted"
        )
        self.assertFalse(unchanged["changed"])
        self.assertEqual("TEACHER", fresh.call("WHOAMI")["user"]["role"])
        audits = [a for a in self.admin.call("AUDIT_LIST")["items"] if a["action"] == "ACCOUNT_ROLE_SET"]
        self.assertEqual(1, len(audits))
        audit = audits[0]
        self.assertEqual(self.admin_id, audit["actor_id"])
        self.assertEqual("admin", audit["actor_username"])
        self.assertEqual(self.student_id, audit["resource_id"])
        detail = json.loads(audit["detail"])
        self.assertEqual("Promoted after review", detail["reason"])
        self.assertEqual("STUDENT", detail["old_role"])
        self.assertEqual("TEACHER", detail["new_role"])
        notices = [
            n for n in fresh.call("NOTIFICATIONS_LIST")["items"] if n["event"] == "ACCOUNT_ROLE_CHANGED"
        ]
        self.assertEqual(1, len(notices))

    def test_last_active_admin_cannot_be_demoted_or_locked(self):
        self.denied(
            self.admin,
            "ACCOUNT_ROLE_SET",
            "LAST_ACTIVE_ADMIN",
            user_id=self.admin_id,
            role="STUDENT",
            reason="Demotion",
        )
        self.denied(
            self.admin,
            "ACCOUNT_ACTIVE_SET",
            "LAST_ACTIVE_ADMIN",
            user_id=self.admin_id,
            active=False,
            reason="Lock",
        )
        self.assertEqual("ADMIN", self.admin.call("WHOAMI")["user"]["role"])
        self.assertEqual([], self.sql("SELECT id FROM audit WHERE action LIKE 'ACCOUNT_%'"))

    def test_other_active_admin_allows_demotion(self):
        self.admin.call("ACCOUNT_ROLE_SET", user_id=self.student_id, role="ADMIN", reason="Backup admin")
        result = self.admin.call(
            "ACCOUNT_ROLE_SET", user_id=self.admin_id, role="STUDENT", reason="Retire admin"
        )
        self.assertTrue(result["changed"])
        self.denied(self.admin, "WHOAMI", "UNAUTHENTICATED")

    def test_teacher_with_owned_class_requires_handover_but_can_be_locked(self):
        classroom = self.teacher.call("CLASS_CREATE", name="Kept class", privacy="PUBLIC")
        self.denied(
            self.admin,
            "ACCOUNT_ROLE_SET",
            "HANDOVER_REQUIRED",
            user_id=self.teacher_id,
            role="STUDENT",
            reason="New role",
        )
        self.admin.call(
            "ACCOUNT_ACTIVE_SET", user_id=self.teacher_id, active=False, reason="Security incident"
        )
        self.assertEqual(
            self.teacher_id,
            self.sql("SELECT owner_id FROM classes WHERE id=?", (classroom["id"],))[0][0],
        )
        self.denied(self.teacher, "CLASS_LIST", "UNAUTHENTICATED")

    def test_teacher_with_owned_room_requires_handover(self):
        self.teacher.call(
            "ROOM_CREATE",
            title="Kept room",
            question_count=1,
            duration_seconds=60,
            privacy="PUBLIC",
            capacity=2,
        )
        self.denied(
            self.admin,
            "ACCOUNT_ROLE_SET",
            "HANDOVER_REQUIRED",
            user_id=self.teacher_id,
            role="ADMIN",
            reason="Promote teacher",
        )

    def test_active_attempt_blocks_role_change_but_lock_preserves_paper(self):
        attempt = self.student.call("PRACTICE_START", question_count=1, duration_seconds=600)[
            "attempt_id"
        ]
        before = self.sql("SELECT status,deadline_at FROM attempts WHERE id=?", (attempt,))[0]
        self.denied(
            self.admin,
            "ACCOUNT_ROLE_SET",
            "ACTIVE_ATTEMPTS",
            user_id=self.student_id,
            role="TEACHER",
            reason="Review role",
        )
        self.admin.call(
            "ACCOUNT_ACTIVE_SET", user_id=self.student_id, active=False, reason="Security lock"
        )
        self.assertEqual(
            before, self.sql("SELECT status,deadline_at FROM attempts WHERE id=?", (attempt,))[0]
        )
        self.assertEqual(
            1, self.sql("SELECT count(*) FROM attempt_items WHERE attempt_id=?", (attempt,))[0][0]
        )

    def test_audit_failure_rolls_back_account_and_session_changes(self):
        with sqlite3.connect(self.db_path) as db:
            db.execute(
                "CREATE TRIGGER reject_admin_audit BEFORE INSERT ON audit WHEN NEW.action='ACCOUNT_ROLE_SET' "
                "BEGIN SELECT RAISE(ABORT,'test admin audit failure'); END"
            )
        self.denied(
            self.admin,
            "ACCOUNT_ROLE_SET",
            "INTERNAL",
            user_id=self.student_id,
            role="TEACHER",
            reason="Promotion requires durable audit",
        )
        self.assertEqual("STUDENT", self.student.call("WHOAMI")["user"]["role"])
        self.assertEqual([], self.sql("SELECT id FROM notifications WHERE event='ACCOUNT_ROLE_CHANGED'"))

    def test_inactive_admin_does_not_count_as_available_backup(self):
        self.admin.call("ACCOUNT_ROLE_SET", user_id=self.student_id, role="ADMIN", reason="Backup admin")
        self.admin.call(
            "ACCOUNT_ACTIVE_SET", user_id=self.student_id, active=False, reason="Backup locked"
        )
        self.denied(
            self.admin,
            "ACCOUNT_ACTIVE_SET",
            "LAST_ACTIVE_ADMIN",
            user_id=self.admin_id,
            active=False,
            reason="Would leave no Admin",
        )

    def test_lock_unlock_requires_fresh_login_and_never_restores_old_sessions(self):
        old = self.client()
        login = old.call("LOGIN", username="student2", password="Demo123!")
        uid, token = login["user"]["id"], login["token"]
        self.admin.call("ACCOUNT_ACTIVE_SET", user_id=uid, active=False, reason="Security lock")
        self.denied(old, "WHOAMI", "UNAUTHENTICATED")
        anonymous = self.client()
        self.denied(anonymous, "LOGIN", "INVALID_CREDENTIALS", username="student2", password="Demo123!")
        unchanged = self.admin.call(
            "ACCOUNT_ACTIVE_SET", user_id=uid, active=False, reason="Still locked"
        )
        self.assertFalse(unchanged["changed"])
        self.admin.call("ACCOUNT_ACTIVE_SET", user_id=uid, active=True, reason="Identity verified")
        self.denied(anonymous, "AUTH_RESUME", "UNAUTHENTICATED", token=token)
        fresh = self.client(user="student2")
        self.assertEqual(uid, fresh.call("WHOAMI")["user"]["id"])
        notices = [
            n
            for n in fresh.call("NOTIFICATIONS_LIST")["items"]
            if n["event"] == "ACCOUNT_STATUS_CHANGED"
        ]
        self.assertEqual(2, len(notices))
        self.assertEqual(
            2, self.sql("SELECT count(*) FROM audit WHERE action='ACCOUNT_ACTIVE_SET'")[0][0]
        )

    def test_invalid_targets_enums_booleans_and_reasons_have_no_effect(self):
        for bad in (None, True, 1.5, "1", 0, -1, 2147483648):
            self.denied(
                self.admin,
                "ACCOUNT_ROLE_SET",
                "INVALID_ARGUMENT",
                user_id=bad,
                role="TEACHER",
                reason="Review",
            )
        for bad in (None, "teacher", "SUPERADMIN", 1):
            self.denied(
                self.admin,
                "ACCOUNT_ROLE_SET",
                "INVALID_ARGUMENT",
                user_id=self.student_id,
                role=bad,
                reason="Review",
            )
        for bad in (None, 1, 0, "true", [], {}):
            self.denied(
                self.admin,
                "ACCOUNT_ACTIVE_SET",
                "INVALID_ARGUMENT",
                user_id=self.student_id,
                active=bad,
                reason="Review",
            )
        for bad in (None, "", " \t\n", "x" * 1001, 1):
            self.denied(
                self.admin,
                "ACCOUNT_ROLE_SET",
                "INVALID_ARGUMENT",
                user_id=self.student_id,
                role="TEACHER",
                reason=bad,
            )
        self.denied(
            self.admin,
            "ACCOUNT_ROLE_SET",
            "NOT_FOUND",
            user_id=2147483647,
            role="TEACHER",
            reason="Review",
        )
        self.assertEqual("STUDENT", self.student.call("WHOAMI")["user"]["role"])

    def test_statistics_match_database_aggregates(self):
        self.student.call("PRACTICE_START", question_count=1, duration_seconds=None)
        self.teacher.call("CLASS_CREATE", name="Stats class", privacy="PUBLIC")
        self.teacher.call(
            "ROOM_CREATE",
            title="Stats room",
            question_count=1,
            duration_seconds=60,
            privacy="PUBLIC",
            capacity=2,
        )
        stats = self.admin.call("SYSTEM_STATS")
        queries = dict(
            users_total="SELECT count(*) FROM users",
            users_active="SELECT count(*) FROM users WHERE active=1",
            pending_questions="SELECT count(*) FROM questions WHERE status='PENDING'",
            classes_total="SELECT count(*) FROM classes",
            questions_total="SELECT count(*) FROM questions",
            rooms_waiting="SELECT count(*) FROM assessments WHERE mode='ROOM' AND status='WAITING'",
            rooms_ongoing="SELECT count(*) FROM assessments WHERE mode='ROOM' AND status='ONGOING'",
            attempts_total="SELECT count(*) FROM attempts",
        )
        self.assertEqual(
            set(queries) | {"users_by_role", "questions_by_status", "assessments_by_mode"}, set(stats)
        )
        for key, query in queries.items():
            self.assertEqual(self.sql(query)[0][0], stats[key], key)
        for key, table, column in (
            ("users_by_role", "users", "role"),
            ("questions_by_status", "questions", "status"),
            ("assessments_by_mode", "assessments", "mode"),
        ):
            self.assertEqual(
                dict(self.sql(f"SELECT {column},count(*) FROM {table} GROUP BY {column}")),
                {row[column]: row["count"] for row in stats[key]},
            )

    def test_audit_is_latest_100_and_has_no_credential_fields_or_values(self):
        with sqlite3.connect(self.db_path) as db:
            db.executemany(
                "INSERT INTO audit(actor_id,action,resource_id,detail,created_at) VALUES(?,'TEST',?,'Reviewed',1)",
                [(self.admin_id, i) for i in range(105)],
            )
        rows = self.admin.call("AUDIT_LIST")["items"]
        self.assertEqual(100, len(rows))
        self.assertEqual(sorted([r["id"] for r in rows], reverse=True), [r["id"] for r in rows])
        fields = {"id", "actor_id", "actor_username", "action", "resource_id", "detail", "created_at"}
        for row in rows:
            self.assertEqual(fields, set(row))
        serialized = json.dumps(rows)
        for secret in ("password_hash", "token_hash", "Demo123!", "$argon2"):
            self.assertNotIn(secret, serialized)
