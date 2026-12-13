"""Four actual Tk clients complete the content-to-results classroom journey."""

from unittest.mock import patch

import test_gui_live


class FourRoleGoldenPath(test_gui_live.TkServerCase):
    def test_admin_teacher_two_students_review_join_edit_submit_timeout_results(self):
        admin, teacher, one, two = [
            self.app(user) for user in ("admin", "teacher", "student1", "student2")
        ]
        admin.create_topic()
        form = self.form(admin, "Create topic")
        self.fill(form, name="Four-role TCP checkpoint")
        self.submit_form(form)
        topic = next(
            row
            for row in self.call(teacher, "TOPICS_LIST")["items"]
            if row["name"] == "Four-role TCP checkpoint"
        )
        authored = [
            ("Which call accepts a TCP connection?", "B"),
            ("What does recv returning zero mean?", "C"),
        ]
        questions = []
        for prompt, key in authored:
            teacher.create_question()
            form = self.form(teacher, "Submit question for approval")
            self.fill(
                form,
                topic_id=f"{topic['id']} · {topic['name']}",
                prompt=prompt,
                A="bind()",
                B="accept()",
                C="Peer closed orderly",
                D="listen()",
                correct_choice=key,
            )
            self.submit_form(form)
            question = self.select(teacher.questions_view, lambda row: row["prompt"] == prompt)
            self.assertEqual(question["status"], "PENDING")
            questions.append(question)
            admin._refresh("QUESTION_LIST", admin.questions_view, {"status": "PENDING"})
            self.idle()
            self.select(admin.questions_view, lambda row: row["id"] == question["id"])
            admin.review_question()
            self.submit_form(self.form(admin, "Review question " + str(question["id"])))

        teacher.create_class()
        form = self.form(teacher, "Create class")
        self.fill(form, name="Four-role checkpoint class", privacy="RESTRICTED")
        self.submit_form(form)
        classroom = self.select(
            teacher.classes_view, lambda row: row["name"] == "Four-role checkpoint class"
        )
        for student in (one, two):
            teacher.add_student()
            form = self.form(teacher, "Add student to " + classroom["name"])
            self.fill(form, user_id=f"{student.user['id']} · {student.user['username']}")
            self.submit_form(form)

        teacher.create_room()
        form = self.form(teacher, "Create room")
        self.fill(
            form,
            title="Four-role live test",
            topic_id=f"{topic['id']} · {topic['name']}",
            class_id=f"{classroom['name']} · #{classroom['id']}",
            question_count=2,
            duration_seconds=12,
            capacity=2,
            privacy="PUBLIC",
        )
        self.submit_form(form)
        room = self.select(teacher.rooms_view, lambda row: row["title"] == "Four-role live test")
        room_id = room["id"]
        for student in (one, two):
            student._refresh("ROOM_LIST", student.rooms_view)
            self.idle()
            self.select(student.rooms_view, lambda row: row["id"] == room_id)
            student.join_room()
            self.pump(
                lambda: room_id in student.room_windows and student.room_windows[room_id].winfo_exists()
            )
        self.pump(lambda: len(teacher.room_windows[room_id].room_data["members"]) == 2)
        self.select(teacher.rooms_view, lambda row: row["id"] == room_id)
        teacher.room_action("ROOM_START")
        self.pump(
            lambda: all(
                app.current_attempt and app.current_attempt["assessment_id"] == room_id
                for app in (one, two)
            )
        )
        self.idle()
        self.assertEqual(one.current_attempt["deadline_at"], two.current_attempt["deadline_at"])
        self.assertNotEqual(one.current_attempt["id"], two.current_attempt["id"])
        self.assertEqual({q["question_id"] for q in one.attempt_items}, {q["id"] for q in questions})
        keys = {q["id"]: key for q, (_, key) in zip(questions, authored)}
        for index, item in enumerate(one.attempt_items):
            one.navigate_question(index)
            one.answer_radios[0].invoke()
            self.idle()
            one.answer_radios["ABCD".index(keys[item["question_id"]])].invoke()
            self.idle()
        two.answer_radios["ABCD".index(keys[two.attempt_items[0]["question_id"]])].invoke()
        self.idle()
        with patch("tkinter.messagebox.askyesno", return_value=True):
            one.submit_attempt()
        first_id, second_id = one.current_attempt["id"], two.current_attempt["id"]
        self.pump(lambda: first_id in one.result_windows)
        self.assertFalse(one.result_windows[first_id].score_visible)
        hidden = self.call(one, "ATTEMPT_RESULT", attempt_id=first_id)
        self.assertNotIn("score", hidden["attempt"])
        self.pump(lambda: two.current_attempt["status"] == "FINALIZED", timeout=17)
        self.pump(lambda: one.result_windows[first_id].score_visible)
        first = self.call(one, "ATTEMPT_RESULT", attempt_id=first_id)
        second = self.call(two, "ATTEMPT_RESULT", attempt_id=second_id)
        self.assertEqual((first["attempt"]["score"], second["attempt"]["score"]), (100, 50))
        self.assertEqual(
            (first["attempt"]["end_reason"], second["attempt"]["end_reason"]), ("MANUAL", "TIMEOUT")
        )
        self.assertTrue(first["feedback_visible"] and second["feedback_visible"])
        owner_results = self.call(teacher, "ROOM_RESULTS", assessment_id=room_id)["items"]
        self.assertEqual(len(owner_results), 2)
        self.assertEqual({row["username"] for row in owner_results}, {"student1", "student2"})
        self.assertEqual(
            self.call(one, "ROOM_DETAIL", assessment_id=room_id)["room"]["status"], "FINISHED"
        )
        audit = self.call(admin, "AUDIT_LIST")["items"]
        self.assertTrue(
            any(row["action"] == "TOPIC_CREATE" and row["resource_id"] == topic["id"] for row in audit)
        )
        self.assertEqual(self.callback_errors, [])
