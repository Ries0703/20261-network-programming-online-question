"""Native Tk widgets exercise real C subprocess/TCP, with private generated data."""

import gc
import time
import unittest
from unittest.mock import patch

from api_client import ServerCase

try:
    import tkinter as tk

    from client.app import TestingApp
except ImportError:
    tk = None


@unittest.skipIf(tk is None, "Native Tk is unavailable in this Python installation")
class TkServerCase(ServerCase):
    def setUp(self):
        try:
            probe = tk.Tk()
            probe.update_idletasks()
            probe.destroy()
        except tk.TclError as exc:
            self.skipTest("A native Tk display is required: " + str(exc))
        super().setUp()
        self.apps = []
        self.callback_errors = []
        self.addCleanup(self.close_apps)

    def close_apps(self):
        for app in self.apps:
            if not app.closed:
                app.root.update_idletasks()
                app.close()
        self.apps.clear()
        gc.collect()

    def pump(self, predicate, timeout=12):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            for app in self.apps:
                if not app.closed:
                    app.root.update()
            self.assertEqual(self.callback_errors, [])
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Native GUI operation timed out: " + " | ".join(app.status.get() for app in self.apps))

    def idle(self):
        self.pump(lambda: all(not app.pending for app in self.apps))

    def app(self, account):
        root = tk.Tk()
        app = TestingApp(root, "127.0.0.1", self.port)
        root.report_callback_exception = lambda kind, error, trace: self.callback_errors.append(
            str(error)
        )
        self.apps.append(app)
        app.connect()
        self.pump(lambda: app.connection.connected and str(app.connect_button["state"]) == "normal")
        app.username.set(account)
        app.password.set("Demo123!")
        app.login()
        self.pump(lambda: app.user is not None and not app.pending)
        return app

    def call(self, app, command, **data):
        result, error = [], []
        app.send(command, data, result.append, error.append)
        self.pump(lambda: bool(result or error))
        self.assertEqual(error, [], command)
        return result[0]

    def form(self, app, title):
        found = []

        def lookup():
            found[:] = [
                window
                for window in app.root.winfo_children()
                if isinstance(window, tk.Toplevel)
                and window.title() == title
                and hasattr(window, "form_widgets")
            ]
            return bool(found)

        self.pump(lookup)
        return found[0]

    def fill(self, form, **values):
        if "question_count" in values:
            form.test_count = values.pop("question_count")
            form.test_topic = values.pop("topic_id", None)
        for key, value in values.items():
            widget = form.form_widgets[key]
            if isinstance(widget, tk.Text):
                widget.delete("1.0", "end")
                widget.insert("1.0", str(value))
            elif widget.winfo_class() == "TCombobox":
                widget.set(str(value))
            else:
                widget.delete(0, "end")
                widget.insert(0, str(value))

    def submit_form(self, form):
        form.submit_form()
        if hasattr(form, "test_count"):
            wizard = next(w for w in form.winfo_children() if hasattr(w, "preview_button"))
            self.pump(lambda: bool(wizard.rows))
            wizard.mode.set("RANDOM")
            wizard.count.set(form.test_count)
            if form.test_topic:
                for tid, enabled in wizard.topics.items():
                    enabled.set(tid == int(form.test_topic.split()[0]))
            wizard.preview_button.invoke()
            self.pump(lambda: wizard.result is not None)
            wizard.confirm_button.invoke()
        self.pump(lambda: not form.winfo_exists())

    def select(self, view, predicate):
        self.pump(lambda: any(predicate(row) for row in view.rows.values()))
        for iid, row in view.rows.items():
            if predicate(row):
                view.tree.selection_set(iid)
                return row
        self.fail("Expected server record was not found")


class NativeGuiLiveTests(TkServerCase):
    def test_admin_operations_boundary_and_locked_student_workspace(self):
        admin = self.app("admin")
        tabs = [admin.notebook.tab(tab, "text") for tab in admin.notebook.tabs()]
        self.assertEqual(
            tabs, ["System overview", "Accounts", "Topics", "Questions", "Activity log", "Notifications"]
        )
        self.assertEqual(len(admin.accounts_view.rows), 5)
        self.assertIn("Users Total: 5", admin.system_summary.get())
        self.assertFalse(hasattr(admin, "stats_canvas"))
        self.assertFalse(hasattr(admin, "question_text"))
        accepted, rejected = [], []
        wire_id = admin.connection.request(
            "PRACTICE_START", {"question_count": 1, "duration_seconds": None}
        )
        admin.pending[wire_id] = ("PRACTICE_START", accepted.append, rejected.append, time.monotonic())
        self.pump(lambda: bool(accepted or rejected))
        self.assertEqual(accepted, [])
        self.assertTrue(rejected[0].startswith("FORBIDDEN:"))

        student = self.app("student2")
        started = self.call(student, "PRACTICE_START", question_count=1, duration_seconds=30)
        student.open_attempt(started["attempt_id"])
        self.idle()
        self.assertTrue(student.attempt_items)
        iid = next(i for i, row in admin.accounts_view.rows.items() if row["id"] == student.user["id"])
        admin.accounts_view.tree.selection_set(iid)
        admin.change_account_active()
        form = self.form(admin, "Change active status - student2")
        self.fill(form, active="False", reason="Suspend test access under account management use case")
        with patch("tkinter.messagebox.askyesno", return_value=True):
            self.submit_form(form)
        self.idle()
        student.send("WHOAMI")
        self.pump(lambda: student.user is None)
        self.assertEqual(
            [student.notebook.tab(tab, "text") for tab in student.notebook.tabs()], ["Sign in"]
        )
        self.assertEqual(student.attempt_items, [])
        self.assertIsNone(student.current_attempt)
        account = next(row for row in admin.accounts_view.rows.values() if row["username"] == "student2")
        self.assertEqual(account["active"], 0)
        self.idle()

    def test_practice_autosave_revision_submit_history_chart_and_abandon(self):
        app = self.app("student1")
        app.start_practice()
        form = self.form(app, "Start practice")
        self.fill(form, title="Native practice verification", question_count=2)
        self.submit_form(form)
        self.pump(lambda: app.current_attempt is not None and not app.pending)
        attempt_id = app.current_attempt["id"]
        question_id = app.attempt_items[0]["question_id"]
        app.answer_radios[0].invoke()
        self.idle()
        app.answer_radios[1].invoke()
        self.idle()
        paper = self.call(app, "ATTEMPT_GET", attempt_id=attempt_id)
        self.assertEqual(
            {row["question_id"]: row["choice"] for row in paper["answers"]}[question_id], "B"
        )
        app.navigate_question(1)
        app.answer_radios[2].invoke()
        self.idle()
        with patch("tkinter.messagebox.askyesno", return_value=True):
            app.submit_attempt()
        self.pump(lambda: app.current_attempt["status"] == "FINALIZED" and not app.pending)
        result = self.call(app, "ATTEMPT_RESULT", attempt_id=attempt_id)
        self.assertTrue(result["score_visible"])
        self.assertTrue(result["feedback_visible"])
        self.assertIsInstance(result["attempt"]["score"], (int, float))
        app.refresh_statistics()
        self.idle()
        self.assertGreaterEqual(app.stats_data["completed_attempts"], 1)
        self.assertTrue(app.stats_canvas.find_all())
        self.assertTrue(any(row["attempt_id"] == attempt_id for row in app.history_view.rows.values()))
        app.start_practice()
        form = self.form(app, "Start practice")
        self.fill(form, question_count=1)
        self.submit_form(form)
        self.pump(
            lambda: (
                app.current_attempt is not None
                and app.current_attempt["id"] != attempt_id
                and app.current_attempt["status"] == "ACTIVE"
                and not app.pending
            )
        )
        with patch("tkinter.messagebox.askyesno", return_value=True):
            app.abandon_attempt()
        self.pump(lambda: app.current_attempt["status"] == "ABANDONED" and not app.pending)

    def test_teacher_admin_approval_and_student_homework_release(self):
        teacher, admin, student = self.app("teacher"), self.app("admin"), self.app("student1")
        teacher.create_question()
        form = self.form(teacher, "Submit question for approval")
        self.assertTrue(form.form_widgets["topic_id"].get(), "The topic must come from TOPICS_LIST")
        prompt = "Native live GUI approval question"
        self.fill(
            form,
            prompt=prompt,
            A="Choice one",
            B="Choice two",
            C="Choice three",
            D="Choice four",
            explanation="Live test authored explanation",
        )
        self.submit_form(form)
        question = self.select(teacher.questions_view, lambda row: row.get("prompt") == prompt)
        self.assertEqual(question["status"], "PENDING")
        admin._refresh("QUESTION_LIST", admin.questions_view, {"status": "PENDING"})
        self.idle()
        self.select(admin.questions_view, lambda row: row["id"] == question["id"])
        admin.review_question()
        self.submit_form(self.form(admin, "Review question " + str(question["id"])))
        approved = self.call(teacher, "QUESTION_LIST")["items"]
        self.assertEqual(
            next(row for row in approved if row["id"] == question["id"])["status"], "APPROVED"
        )
        teacher.create_class()
        form = self.form(teacher, "Create class")
        self.fill(form, name="Native homework class", privacy="PRIVATE")
        self.submit_form(form)
        classroom = self.select(teacher.classes_view, lambda row: row["name"] == "Native homework class")
        student.join_class(manual=True)
        form = self.form(student, "Request class membership")
        self.fill(form, class_id=classroom["id"], code=classroom["code"])
        self.submit_form(form)
        self.assertEqual(
            self.select(student.classes_view, lambda row: row["id"] == classroom["id"])["member_status"],
            "ACTIVE",
        )
        teacher.create_homework()
        form = self.form(teacher, "Publish homework to classes")
        now = self.call(teacher, "PING")["server_time"]
        self.fill(
            form,
            title="Native homework verification",
            class_ids=classroom["id"],
            question_count=2,
            duration_seconds=60,
            opens_at=int(now) - 5,
            due_at=int(now) + 120,
            release_policy="MANUAL",
        )
        self.submit_form(form)
        homework = self.select(
            teacher.homeworks_view, lambda row: row["title"] == "Native homework verification"
        )
        student._refresh("HOMEWORK_LIST", student.homeworks_view)
        self.idle()
        self.select(student.homeworks_view, lambda row: row["id"] == homework["id"])
        student.start_homework()
        self.pump(lambda: student.current_attempt is not None and not student.pending)
        attempt_id = student.current_attempt["id"]
        student.answer_radios[0].invoke()
        self.idle()
        with patch("tkinter.messagebox.askyesno", return_value=True):
            student.submit_attempt()
        self.pump(lambda: student.current_attempt["status"] == "FINALIZED" and not student.pending)
        hidden = self.call(student, "ATTEMPT_RESULT", attempt_id=attempt_id)
        self.assertFalse(hidden["score_visible"])
        teacher.homework_results()
        self.idle()
        rows = self.call(teacher, "HOMEWORK_RESULTS", assessment_id=homework["id"])["items"]
        self.assertTrue(rows[0]["representative_grade"])
        with patch("tkinter.messagebox.askyesno", return_value=True):
            teacher.release_homework()
        self.idle()
        released = self.call(student, "ATTEMPT_RESULT", attempt_id=attempt_id)
        self.assertTrue(released["score_visible"])
        self.assertFalse(released["feedback_visible"])

    def test_two_students_room_independent_autosave_and_server_timeout(self):
        one, two = self.app("student1"), self.app("student2")
        one.create_room()
        form = self.form(one, "Create room")
        self.fill(
            form,
            title="Native shared room verification",
            question_count=2,
            duration_seconds=8,
            capacity=2,
        )
        self.submit_form(form)
        room = self.select(one.rooms_view, lambda row: row["title"] == "Native shared room verification")
        room_id = room["id"]
        for app in (one, two):
            app.join_room(manual=True)
            form = self.form(app, "Join room")
            self.fill(form, assessment_id=room_id)
            self.submit_form(form)
        self.select(one.rooms_view, lambda row: row["id"] == room_id)
        one.room_action("ROOM_START")
        self.idle()
        attempts = [
            self.call(app, "ROOM_DETAIL", assessment_id=room_id)["own_attempt_id"] for app in (one, two)
        ]
        self.assertNotEqual(*attempts)
        for app, attempt in zip((one, two), attempts):
            app.open_attempt(attempt)
        self.idle()
        one.answer_radios[0].invoke()
        two.answer_radios[1].invoke()
        self.idle()
        for app, choice in ((one, "A"), (two, "B")):
            self.assertEqual(app.confirmed_answers[app.attempt_items[0]["question_id"]], choice)
            self.assertLess(
                self.call(app, "PING")["server_time"],
                app.current_attempt["deadline_at"],
                "Autosave must be confirmed before the server deadline",
            )
        first = self.call(one, "ATTEMPT_GET", attempt_id=attempts[0])
        second = self.call(two, "ATTEMPT_GET", attempt_id=attempts[1])
        self.assertEqual(
            [row["question_id"] for row in first["items"]],
            [row["question_id"] for row in second["items"]],
        )
        self.assertEqual(first["answers"][0]["choice"], "A")
        self.assertEqual(second["answers"][0]["choice"], "B")
        self.pump(
            lambda: one.current_attempt["status"] == two.current_attempt["status"] == "FINALIZED",
            timeout=12,
        )
        for app, attempt in zip((one, two), attempts):
            result = self.call(app, "ATTEMPT_RESULT", attempt_id=attempt)
            self.assertEqual(result["attempt"]["end_reason"], "TIMEOUT")
            self.assertTrue(result["score_visible"])
        self.assertEqual(
            self.call(one, "ROOM_DETAIL", assessment_id=room_id)["room"]["status"], "FINISHED"
        )
