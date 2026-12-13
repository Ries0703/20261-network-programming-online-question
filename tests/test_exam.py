"""Real TCP checks for isolated attempts, room roster and release gates."""

import sqlite3
import time

from api_client import ApiError, ServerCase


class ExamTests(ServerCase):
    def sql(self, query, parameters=()):
        with sqlite3.connect(self.db_path) as db:
            return db.execute(query, parameters).fetchall()

    def start_practice(self, client, **extra):
        return client.call("PRACTICE_START", question_count=2, duration_seconds=None, **extra)

    def test_practice_snapshot_revision_final_set_and_private_history(self):
        student = self.client(user="student1")
        other = self.client(user="student2")
        start = self.start_practice(student)
        attempt_id = start["attempt_id"]
        paper = student.call("ATTEMPT_GET", attempt_id=attempt_id)
        self.assertEqual(len(paper["items"]), 2)
        self.assertNotIn("correct_choice", paper["items"][0])
        question_id = paper["items"][0]["question_id"]
        student.call("ANSWER_SET", attempt_id=attempt_id, question_id=question_id, choice="A")
        student.call("ANSWER_SET", attempt_id=attempt_id, question_id=question_id, choice="B")
        self.assertEqual(student.call("ATTEMPT_GET", attempt_id=attempt_id)["answers"][0]["choice"], "B")
        with self.assertRaises(ApiError):
            student.call(
                "ATTEMPT_SUBMIT", attempt_id=attempt_id, answers={str(question_id): "C", "999999": "A"}
            )
        self.assertEqual(student.call("ATTEMPT_GET", attempt_id=attempt_id)["answers"][0]["choice"], "B")
        result = student.call("ATTEMPT_SUBMIT", attempt_id=attempt_id, answers={str(question_id): "A"})
        self.assertEqual(result["attempt"]["status"], "FINALIZED")
        again = student.call("ATTEMPT_SUBMIT", attempt_id=attempt_id)
        self.assertEqual(result["attempt"]["finalized_at"], again["attempt"]["finalized_at"])
        notifications = student.call("NOTIFICATIONS_LIST")["items"]
        finalized = [n for n in notifications if n["event"] == "ATTEMPT_FINALIZED"]
        self.assertEqual(len(finalized), 1)
        self.assertTrue(student.call("ATTEMPT_RESULT", attempt_id=attempt_id)["feedback_visible"])
        with self.assertRaises(ApiError):
            other.call("ATTEMPT_GET", attempt_id=attempt_id)
        self.assertEqual(other.call("HISTORY")["items"], [])
        self.assertEqual(student.call("STATISTICS")["completed_attempts"], 1)

    def test_room_fixed_roster_shared_paper_and_independent_results(self):
        teacher = self.client(user="teacher")
        first = self.client(user="student1")
        second = self.client(user="student2")
        room = teacher.call(
            "ROOM_CREATE",
            title="Room test",
            question_count=2,
            duration_seconds=30,
            privacy="PUBLIC",
            capacity=2,
        )
        room_id = room["assessment_id"]
        first.call("ROOM_JOIN", assessment_id=room_id)
        second.call("ROOM_JOIN", assessment_id=room_id)
        teacher.call("ROOM_START", assessment_id=room_id)
        one = first.call("ROOM_DETAIL", assessment_id=room_id)["own_attempt_id"]
        two = second.call("ROOM_DETAIL", assessment_id=room_id)["own_attempt_id"]
        self.assertNotEqual(one, two)
        paper_one = first.call("ATTEMPT_GET", attempt_id=one)
        paper_two = second.call("ATTEMPT_GET", attempt_id=two)
        self.assertEqual(paper_one["items"], paper_two["items"])
        with self.assertRaises(ApiError):
            teacher.call("ROOM_JOIN", assessment_id=room_id)
        first.call("ATTEMPT_SUBMIT", attempt_id=one)
        hidden = first.call("ATTEMPT_RESULT", attempt_id=one)
        self.assertFalse(hidden["score_visible"])
        self.assertFalse(hidden["feedback_visible"])
        self.assertNotIn("score", hidden["attempt"])
        self.assertNotIn("items", hidden)
        self.assertEqual(second.call("ATTEMPT_GET", attempt_id=two)["attempt"]["status"], "ACTIVE")
        teacher.call("ROOM_END", assessment_id=room_id)
        self.assertEqual(
            second.call("ATTEMPT_RESULT", attempt_id=two)["attempt"]["end_reason"], "OWNER_ENDED"
        )
        with self.assertRaises(ApiError):
            first.call("ROOM_RESULTS", assessment_id=room_id)

    def test_snapshot_survives_source_edit_and_restart(self):
        student = self.client(user="student1")
        attempt_id = self.start_practice(student)["attempt_id"]
        paper = student.call("ATTEMPT_GET", attempt_id=attempt_id)
        question = paper["items"][0]
        self.sql(
            "UPDATE questions SET prompt='Edited later',correct_choice='D' WHERE id=?",
            (question["question_id"],),
        )
        student.call(
            "ANSWER_SET", attempt_id=attempt_id, question_id=question["question_id"], choice="A"
        )
        self.restart()
        resumed = self.client(user="student1").call("ATTEMPT_GET", attempt_id=attempt_id)
        self.assertEqual(resumed["items"], paper["items"])
        self.assertEqual(resumed["answers"][0]["choice"], "A")

    def test_only_approved_question_and_topic_are_selected(self):
        student = self.client(user="student1")
        self.sql("UPDATE questions SET status='PENDING'")
        with self.assertRaises(ApiError) as missing:
            self.start_practice(student)
        self.assertEqual(missing.exception.code, "INSUFFICIENT_QUESTIONS")
        self.sql("UPDATE questions SET status='APPROVED'")
        self.sql("UPDATE topics SET status='PENDING'")
        with self.assertRaises(ApiError):
            self.start_practice(student)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM attempts")[0][0], 0)

    def test_offline_joined_member_gets_attempt_and_class_room_waits_close(self):
        teacher = self.client(user="teacher")
        student = self.client(user="student1")
        classroom = teacher.call("CLASS_CREATE", name="Formal room", privacy="PRIVATE")
        teacher.call("CLASS_ADD", class_id=classroom["id"], user_id=student.call("WHOAMI")["user"]["id"])
        room = teacher.call(
            "ROOM_CREATE",
            title="Formal",
            class_id=classroom["id"],
            question_count=1,
            duration_seconds=30,
            privacy="RESTRICTED",
            capacity=3,
        )
        room_id = room["assessment_id"]
        student.call("ROOM_JOIN", assessment_id=room_id)
        student.close()
        teacher.call("ROOM_START", assessment_id=room_id)
        student = self.client(user="student1")
        attempt_id = student.call("ROOM_DETAIL", assessment_id=room_id)["own_attempt_id"]
        submitted = student.call("ATTEMPT_SUBMIT", attempt_id=attempt_id)
        self.assertFalse(submitted["score_visible"])
        self.assertFalse(submitted["feedback_visible"])
        self.assertNotIn("score", submitted["attempt"])
        teacher.call("ROOM_END", assessment_id=room_id)
        self.assertTrue(student.call("ATTEMPT_RESULT", attempt_id=attempt_id)["feedback_visible"])
        self.assertEqual(
            student.call("ATTEMPT_RESULT", attempt_id=attempt_id)["attempt"]["end_reason"], "MANUAL"
        )

    def test_private_room_code_does_not_bypass_class_membership(self):
        teacher = self.client(user="teacher")
        outsider = self.client(user="student2")
        classroom = teacher.call("CLASS_CREATE", name="Private room class", privacy="PRIVATE")
        room = teacher.call(
            "ROOM_CREATE",
            title="Private scoped",
            class_id=classroom["id"],
            question_count=1,
            duration_seconds=30,
            privacy="PRIVATE",
            capacity=3,
        )
        with self.assertRaises(ApiError):
            outsider.call(
                "ROOM_JOIN", assessment_id=room["assessment_id"], access_code=room["access_code"]
            )

    def test_student_room_owner_cannot_read_early_scores_through_overview(self):
        owner = self.client(user="student1")
        participant = self.client(user="student2")
        room_id = owner.call(
            "ROOM_CREATE",
            title="Personal result gate",
            question_count=1,
            duration_seconds=30,
            privacy="PUBLIC",
            capacity=2,
        )["assessment_id"]
        owner.call("ROOM_JOIN", assessment_id=room_id)
        participant.call("ROOM_JOIN", assessment_id=room_id)
        owner.call("ROOM_START", assessment_id=room_id)
        own_attempt = owner.call("ROOM_DETAIL", assessment_id=room_id)["own_attempt_id"]
        owner.call("ATTEMPT_SUBMIT", attempt_id=own_attempt)
        early = owner.call("ROOM_RESULTS", assessment_id=room_id)["items"]
        self.assertEqual(len(early), 2)
        for row in early:
            for key in ("score", "correct_count", "valid_count"):
                self.assertNotIn(key, row)
        owner.call("ROOM_END", assessment_id=room_id)
        closed = owner.call("ROOM_RESULTS", assessment_id=room_id)["items"]
        self.assertTrue(all("score" in row for row in closed))

    def test_previous_class_owner_loses_room_management_and_overview(self):
        teacher = self.client(user="teacher")
        replacement = self.client(user="teacher2")
        student = self.client(user="student1")
        class_id = teacher.call("CLASS_CREATE", name="Changed class owner", privacy="PRIVATE")["id"]
        teacher.call("CLASS_ADD", class_id=class_id, user_id=student.call("WHOAMI")["user"]["id"])
        rooms = []
        for title in ("Waiting ownership", "Ongoing ownership"):
            room_id = teacher.call(
                "ROOM_CREATE",
                title=title,
                class_id=class_id,
                question_count=1,
                duration_seconds=30,
                privacy="RESTRICTED",
                capacity=2,
            )["assessment_id"]
            student.call("ROOM_JOIN", assessment_id=room_id)
            rooms.append(room_id)
        teacher.call("ROOM_START", assessment_id=rooms[1])
        self.sql(
            "UPDATE classes SET owner_id=? WHERE id=?",
            (replacement.call("WHOAMI")["user"]["id"], class_id),
        )
        for room_id in rooms:
            for command in ("ROOM_START", "ROOM_END", "ROOM_DETAIL", "ROOM_RESULTS"):
                with self.subTest(command=command, room=room_id):
                    response = teacher.raw(command, assessment_id=room_id)
                    self.assertFalse(response["ok"])
                    self.assertEqual(response["error"]["code"], "FORBIDDEN")
        self.assertFalse(
            any(row["assessment_id"] in rooms for row in teacher.call("ROOM_LIST")["items"])
        )
        own_attempt = student.call("ROOM_DETAIL", assessment_id=rooms[1])["own_attempt_id"]
        self.assertEqual(
            student.call("ATTEMPT_GET", attempt_id=own_attempt)["attempt"]["status"], "ACTIVE"
        )

    def test_deadline_finalizes_saved_answers_and_blocks_late_writes(self):
        student = self.client(user="student1")
        start = student.call("PRACTICE_START", question_count=1, duration_seconds=1)
        attempt_id = start["attempt_id"]
        question_id = student.call("ATTEMPT_GET", attempt_id=attempt_id)["items"][0]["question_id"]
        student.call("ANSWER_SET", attempt_id=attempt_id, question_id=question_id, choice="A")
        time.sleep(1.2)
        with self.assertRaises(ApiError):
            student.call("ANSWER_SET", attempt_id=attempt_id, question_id=question_id, choice="B")
        result = student.call("ATTEMPT_RESULT", attempt_id=attempt_id)
        self.assertEqual(result["attempt"]["end_reason"], "TIMEOUT")
        self.assertEqual(result["answers"][0]["choice"], "A")

    def test_room_timeout_notifies_finished_once_without_request_trigger(self):
        teacher = self.client(user="teacher")
        student = self.client(user="student1")
        room_id = teacher.call(
            "ROOM_CREATE",
            title="Timer event",
            question_count=1,
            duration_seconds=1,
            privacy="PUBLIC",
            capacity=2,
        )["assessment_id"]
        student.call("ROOM_JOIN", assessment_id=room_id)
        teacher.call("ROOM_START", assessment_id=room_id)
        time.sleep(1.5)
        events = self.sql(
            "SELECT event,data_json FROM notifications WHERE event IN ('ATTEMPT_FINALIZED','ROOM_FINISHED')"
        )
        self.assertEqual(sum(e[0] == "ATTEMPT_FINALIZED" for e in events), 1)
        self.assertEqual(sum(e[0] == "ROOM_FINISHED" for e in events), 2)

    def test_untimed_abandon_does_not_release_feedback_or_grade(self):
        student = self.client(user="student1")
        attempt_id = self.start_practice(student)["attempt_id"]
        student.call("PRACTICE_ABANDON", attempt_id=attempt_id)
        result = student.call("ATTEMPT_RESULT", attempt_id=attempt_id)
        self.assertFalse(result["score_visible"])
        self.assertFalse(result["feedback_visible"])
        self.assertNotIn("score", result["attempt"])
        self.assertEqual(student.call("STATISTICS")["completed_attempts"], 0)

    def test_homework_resume_quota_manual_total_feedback_waits_due(self):
        teacher = self.client(user="teacher")
        student = self.client(user="student1")
        stranger = self.client(user="student2")
        classroom = teacher.call("CLASS_CREATE", name="Exam recipients", privacy="PRIVATE")
        teacher.call("CLASS_ADD", class_id=classroom["id"], user_id=student.call("WHOAMI")["user"]["id"])
        now = int(time.time())
        homework = teacher.call(
            "HOMEWORK_CREATE",
            title="Homework gate",
            class_ids=[classroom["id"]],
            question_count=2,
            duration_seconds=30,
            opens_at=now - 30,
            due_at=now + 2,
            quota=2,
            grade_policy="FIRST",
            release_policy="MANUAL",
        )
        assessment_id = homework["assessment_id"]
        with self.assertRaises(ApiError):
            stranger.call("HOMEWORK_START", assessment_id=assessment_id)
        first = student.call("HOMEWORK_START", assessment_id=assessment_id)
        self.assertEqual(
            first["attempt_id"],
            student.call("HOMEWORK_START", assessment_id=assessment_id)["attempt_id"],
        )
        student.call("ATTEMPT_SUBMIT", attempt_id=first["attempt_id"])
        hidden = student.call("ATTEMPT_RESULT", attempt_id=first["attempt_id"])
        self.assertFalse(hidden["score_visible"])
        self.assertNotIn("score", hidden["attempt"])
        teacher.call("HOMEWORK_RELEASE", assessment_id=assessment_id)
        released = student.call("ATTEMPT_RESULT", attempt_id=first["attempt_id"])
        self.assertTrue(released["score_visible"])
        self.assertFalse(released["feedback_visible"])
        time.sleep(2.2)
        self.assertTrue(
            student.call("ATTEMPT_RESULT", attempt_id=first["attempt_id"])["feedback_visible"]
        )

    def test_statistics_uses_first_homework_grade_without_weighting_retry(self):
        self.assert_statistics_policy("FIRST", 100)

    def test_statistics_uses_latest_homework_grade(self):
        self.assert_statistics_policy("LATEST", 0)

    def test_statistics_uses_best_homework_grade(self):
        self.assert_statistics_policy("BEST", 100)

    def assert_statistics_policy(self, policy, expected):
        teacher = self.client(user="teacher")
        student = self.client(user="student1")
        classroom = teacher.call("CLASS_CREATE", name="Representative statistics", privacy="PRIVATE")
        teacher.call("CLASS_ADD", class_id=classroom["id"], user_id=student.call("WHOAMI")["user"]["id"])
        now = int(time.time())
        homework = teacher.call(
            "HOMEWORK_CREATE",
            title=policy + " policy",
            class_ids=[classroom["id"]],
            question_count=1,
            duration_seconds=30,
            opens_at=now - 30,
            due_at=now + 60,
            quota=2,
            grade_policy=policy,
            release_policy="MANUAL",
        )
        for correct in (True, False):
            attempt_id = student.call("HOMEWORK_START", assessment_id=homework["assessment_id"])[
                "attempt_id"
            ]
            question_id, key = self.sql(
                "SELECT question_id,correct_choice FROM attempt_items WHERE attempt_id=?", (attempt_id,)
            )[0]
            choice = key if correct else ("B" if key == "A" else "A")
            student.call("ATTEMPT_SUBMIT", attempt_id=attempt_id, answers={str(question_id): choice})
        with self.assertRaises(ApiError) as exhausted:
            student.call("HOMEWORK_START", assessment_id=homework["assessment_id"])
        self.assertEqual(exhausted.exception.code, "QUOTA_EXHAUSTED")
        teacher.call("HOMEWORK_RELEASE", assessment_id=homework["assessment_id"])
        stats = student.call("STATISTICS")
        self.assertEqual(stats["completed_attempts"], 2)
        self.assertEqual(stats["completed_homework"], 1)
        self.assertEqual(stats["average_score"], expected)
        self.assertEqual(stats["highest_score"], expected)
        self.assertIsNone(stats["accuracy"])
        self.assertEqual(stats["by_topic"], [])
        self.assertEqual(teacher.call("STATISTICS")["average_score"], expected)
        self.assertEqual(self.client(user="teacher2").call("STATISTICS")["completed_attempts"], 0)
        self.sql(
            "UPDATE assessments SET due_at=? WHERE id=?",
            (int(time.time()) - 1, homework["assessment_id"]),
        )
        closed = student.call("STATISTICS")
        self.assertEqual(closed["accuracy"], expected)
        self.assertEqual(closed["by_topic"][0]["accuracy"], expected)
