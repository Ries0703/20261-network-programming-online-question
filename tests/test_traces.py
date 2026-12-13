"""Real TCP tests against an isolated SQLite database."""

import json
import sqlite3

from api_client import ServerCase


class TraceTests(ServerCase):
    def test_admission_filters_totals_and_restart(self):
        guest = self.client()
        self.assertEqual("UNAUTHENTICATED", guest.raw("TRACES_LIST")["error"]["code"])
        admin = self.client("admin")
        student = self.client("student1")
        for actor in (student, self.client("teacher")):
            self.assertEqual("FORBIDDEN", actor.raw("TRACES_LIST")["error"]["code"])
        uid = student.call("WHOAMI")["user"]["id"]
        denied = student.raw("SYSTEM_STATS")
        logout = student.raw("LOGOUT")
        self.assertGreater(logout["trace_id"], denied["trace_id"])
        stats = admin.call("TRACES_LIST", user_id=uid, limit=1)
        self.assertEqual((4, 1), (stats["total"], stats["errors"]))
        self.assertEqual([logout["trace_id"]], [row["id"] for row in stats["items"]])
        self.assertGreaterEqual(stats["max_duration_ms"], stats["avg_duration_ms"])
        match = admin.call("TRACES_LIST", user_id=uid, command="SYSTEM_STATS", result="FORBIDDEN")
        (row,) = match["items"]
        self.assertEqual(
            {"id", "user_id", "command", "request_id", "result", "duration_ms", "created_at"}, set(row)
        )
        self.assertEqual(denied["request_id"], row["request_id"])
        self.assertEqual(denied["trace_id"], row["id"])
        self.assertGreaterEqual(row["duration_ms"], 0)
        self.assertGreater(row["created_at"], 0)
        self.restart()
        admin = self.client("admin")
        self.assertEqual(match, admin.call("TRACES_LIST", trace_id=row["id"]))
        self.assertGreater(admin.raw("WHOAMI")["trace_id"], logout["trace_id"])

    def test_bad_frames_unknown_commands_and_secrets(self):
        guest = self.client()
        guest.socket.sendall(b"{broken\n")
        bad = json.loads(guest.stream.readline())
        self.assertEqual("BAD_REQUEST", bad["error"]["code"])
        guest.raw("SECRET_COMMAND")
        guest.raw("SECRET\nCOMMAND")
        guest.raw("LOGIN", username="student1", password="SECRET_PASSWORD")
        admin = self.client("admin")
        traces = admin.call("TRACES_LIST", user_id=0)
        self.assertEqual(
            ["LOGIN", "MALFORMED", "UNKNOWN", "MALFORMED"], [row["command"] for row in traces["items"]]
        )
        self.assertEqual(bad["trace_id"], traces["items"][-1]["id"])
        self.log.seek(0)
        self.assertNotIn("SECRET", json.dumps(traces) + self.log.read())
        before = admin.call("TRACES_LIST")
        for command in ("HEALTH", "PING", "TRACES_LIST"):
            self.assertNotIn("trace_id", admin.raw(command))
        for data in (
            dict(limit=201),
            dict(limit=0),
            dict(trace_id=0),
            dict(user_id=False),
            dict(command=[]),
            dict(result="OK' OR 1=1"),
        ):
            self.assertEqual("INVALID_ARGUMENT", admin.raw("TRACES_LIST", **data)["error"]["code"])
        self.assertEqual(before, admin.call("TRACES_LIST"))

    def test_retention_and_trace_failure_does_not_change_outcome(self):
        admin = self.client("admin")
        with sqlite3.connect(self.db_path) as db:
            db.execute("""WITH RECURSIVE seq(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM seq WHERE n<5000)
                       INSERT INTO request_traces(user_id,command,request_id,result,duration_ms,created_at)
                       SELECT 0,'WHOAMI',n,'OK',1,1 FROM seq""")
            response = admin.raw("WHOAMI")
            stats = admin.call("TRACES_LIST")
            self.assertEqual(5000, stats["total"])
            self.assertEqual(100, len(stats["items"]))
            self.assertEqual(response["trace_id"], stats["items"][0]["id"])
            self.assertEqual(0, admin.call("TRACES_LIST", trace_id=1)["total"])
            db.execute("""CREATE TRIGGER fail_trace BEFORE INSERT ON request_traces
                       BEGIN SELECT RAISE(ABORT,'trace storage full'); END""")
            self.assertTrue(admin.raw("LOGOUT")["ok"])
            self.assertEqual("UNAUTHENTICATED", admin.raw("WHOAMI")["error"]["code"])
