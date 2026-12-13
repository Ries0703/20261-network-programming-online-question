"""Membership changes preserve published work and existing exam snapshots."""

import time

from api_client import ServerCase


class FinalManageTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.teacher = self.client(user="teacher")
        self.student = self.client(user="student1")
        self.user_id = self.student.call("WHOAMI")["user"]["id"]
        self.cls = self.teacher.call("CLASS_CREATE", name="Final", privacy="PUBLIC")["id"]
        self.member = dict(class_id=self.cls, user_id=self.user_id)

    def test_request_state_and_authority(self):
        self.student.call("CLASS_JOIN", class_id=self.cls)
        self.assertEqual("FORBIDDEN", self.student.raw("CLASS_REJECT", **self.member)["error"]["code"])
        self.assertEqual("CONFLICT", self.teacher.raw("CLASS_REMOVE", **self.member)["error"]["code"])
        self.teacher.call("CLASS_REJECT", **self.member)
        self.assertEqual([], self.teacher.call("CLASS_MEMBERS", class_id=self.cls)["items"])
        self.student.call("CLASS_JOIN", class_id=self.cls)
        self.teacher.call("CLASS_APPROVE", **self.member)
        self.assertEqual("CONFLICT", self.teacher.raw("CLASS_REJECT", **self.member)["error"]["code"])
        self.assertFalse(self.student.raw("CLASS_LEAVE", **self.member)["ok"])
        self.assertEqual("LEFT", self.student.call("CLASS_LEAVE", class_id=self.cls)["status"])
        self.assertEqual([], self.teacher.call("CLASS_MEMBERS", class_id=self.cls)["items"])

    def test_removal_only_clears_waiting_room(self):
        self.teacher.call("CLASS_ADD", **self.member)
        now = int(time.time())
        hw = self.teacher.call(
            "HOMEWORK_CREATE",
            title="Published",
            class_ids=[self.cls],
            question_count=1,
            opens_at=now - 1,
            due_at=now + 600,
            duration_seconds=60,
        )

        def join(title):
            room = self.teacher.call(
                "ROOM_CREATE",
                title=title,
                class_id=self.cls,
                privacy="RESTRICTED",
                duration_seconds=120,
                question_count=1,
                capacity=2,
            )
            self.student.call("ROOM_JOIN", assessment_id=room["id"])
            return room["id"]

        waiting, ongoing = join("Waiting"), join("Ongoing")
        self.teacher.call("ROOM_START", assessment_id=ongoing)
        attempt = self.student.call("ROOM_DETAIL", assessment_id=ongoing)["own_attempt_id"]
        self.teacher.call("CLASS_REMOVE", **self.member)
        self.assertEqual([], self.teacher.call("ROOM_DETAIL", assessment_id=waiting)["members"])
        self.assertFalse(self.student.raw("ROOM_JOIN", assessment_id=waiting)["ok"])
        self.assertEqual(
            attempt, self.student.call("ROOM_DETAIL", assessment_id=ongoing)["own_attempt_id"]
        )
        self.assertEqual(
            "ACTIVE", self.student.call("ATTEMPT_GET", attempt_id=attempt)["attempt"]["status"]
        )
        self.student.call("HOMEWORK_START", assessment_id=hw["id"])

    def test_deactivate_keeps_attempt_snapshot(self):
        admin = self.client(user="admin")
        attempt = self.student.call("PRACTICE_START", question_count=1, duration_seconds=None)[
            "attempt_id"
        ]
        paper = self.student.call("ATTEMPT_GET", attempt_id=attempt)["items"]
        qid = paper[0]["question_id"]
        self.assertEqual(
            "FORBIDDEN", self.teacher.raw("QUESTION_DEACTIVATE", question_id=qid)["error"]["code"]
        )
        self.assertEqual("REJECTED", admin.call("QUESTION_DEACTIVATE", question_id=qid)["status"])
        self.assertEqual("CONFLICT", admin.raw("QUESTION_DEACTIVATE", question_id=qid)["error"]["code"])
        self.assertNotIn(qid, [q["id"] for q in admin.call("QUESTION_LIST", status="APPROVED")["items"]])
        self.assertEqual(paper, self.student.call("ATTEMPT_GET", attempt_id=attempt)["items"])
