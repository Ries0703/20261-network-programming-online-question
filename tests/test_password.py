import sqlite3

from api_client import ServerCase


class PasswordChange(ServerCase):
    def test_change_requires_current_password_and_keeps_session_on_failure(self):
        c = self.client()
        self.assertEqual(c.raw("CHANGE_PASSWORD")["error"]["code"], "UNAUTHENTICATED")
        c.call("LOGIN", username="student1", password="Demo123!")
        for current, new, code in [
            ("incorrect", "Updated123!", "INVALID_CREDENTIALS"),
            ("Demo123!", "short", "INVALID_ARGUMENT"),
            ("Demo123!", "x" * 129, "INVALID_ARGUMENT"),
            ("Demo123!", "Demo123!", "INVALID_ARGUMENT"),
            ("", "Updated123!", "INVALID_ARGUMENT"),
        ]:
            with self.subTest(code=code, length=len(new)):
                response = c.raw("CHANGE_PASSWORD", current_password=current, new_password=new)
                self.assertEqual(response["error"]["code"], code)
        self.assertEqual(c.call("WHOAMI")["user"]["username"], "student1")
        self.client(user="student1")

    def test_only_own_password_changes_and_old_session_is_revoked(self):
        other = self.client(user="student2")
        for username in ("student1", "teacher", "admin"):
            with self.subTest(username=username):
                c = self.client()
                login = c.call("LOGIN", username=username, password="Demo123!")
                c.call(
                    "CHANGE_PASSWORD",
                    current_password="Demo123!",
                    new_password="Updated123!",
                    user_id=other.call("WHOAMI")["user"]["id"],
                )
                self.assertEqual(c.raw("WHOAMI")["error"]["code"], "UNAUTHENTICATED")
                self.assertEqual(
                    c.raw("AUTH_RESUME", token=login["token"])["error"]["code"], "UNAUTHENTICATED"
                )
                old = c.raw("LOGIN", username=username, password="Demo123!")
                self.assertEqual(old["error"]["code"], "INVALID_CREDENTIALS")
                self.assertEqual(
                    c.call("LOGIN", username=username, password="Updated123!")["user"], login["user"]
                )
        self.assertEqual(other.call("WHOAMI")["user"]["username"], "student2")
        self.client(user="student2")

    def test_failed_revocation_rolls_back_password(self):
        c = self.client(user="teacher")
        with sqlite3.connect(self.db_path) as db:
            db.execute("""CREATE TRIGGER reject_revoke BEFORE UPDATE ON sessions
                          BEGIN SELECT RAISE(ABORT, 'test rollback'); END""")
        result = c.raw("CHANGE_PASSWORD", current_password="Demo123!", new_password="Updated123!")
        self.assertEqual(result["error"]["code"], "INTERNAL")
        self.assertEqual(c.call("WHOAMI")["user"]["username"], "teacher")
        with db:
            db.execute("DROP TRIGGER reject_revoke")
        db.close()
        self.client(user="teacher")
