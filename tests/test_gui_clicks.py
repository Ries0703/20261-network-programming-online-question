"""Mapped Tk interaction with a private C server. Only native confirmation dialogs are stubbed."""

import gc
import time
import unittest
from unittest.mock import patch

from api_client import ServerCase

try:
    import tkinter as tk

    from client.app import TestingApp
    from client.shared.widgets import RecordsView
except ImportError:
    tk = None


def descendants(parent):
    for child in parent.winfo_children():
        if not isinstance(child, tk.Toplevel):
            yield child
            yield from descendants(child)


@unittest.skipIf(tk is None, "Tk is unavailable")
class GuiClickTests(ServerCase):
    def setUp(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.update_idletasks()
        root.destroy()
        super().setUp()
        self.apps = []
        self.errors = []
        self.addCleanup(self.close_windows)

    def close_windows(self):
        for app in self.apps:
            app.close()
        self.apps.clear()
        gc.collect()

    def settle(self, ready=lambda: True):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            for app in self.apps:
                app.root.update()
            self.assertFalse(self.errors, self.errors)
            if ready() and all(not app.pending for app in self.apps):
                return
            time.sleep(0.01)
        self.fail([app.status.get() for app in self.apps])

    def click(self, widget, x=None, y=None):
        widget.winfo_toplevel().lift()
        self.settle()
        self.assertTrue(widget.winfo_viewable(), str(widget))
        if x is None:
            x, y = widget.winfo_width() // 2, widget.winfo_height() // 2
        target = widget.winfo_containing(widget.winfo_rootx() + x, widget.winfo_rooty() + y)
        self.assertEqual(target, widget, "Click target obscured or clipped")
        for event in ("<Enter>", "<ButtonPress-1>", "<ButtonRelease-1>"):
            widget.event_generate(event, x=x, y=y)
        self.settle()

    def button(self, parent, label):
        matches = [
            w
            for w in descendants(parent)
            if w.winfo_class() == "TButton" and w["text"] == label and w.winfo_viewable()
        ]
        self.assertEqual(len(matches), 1, label)
        self.assertFalse(matches[0].instate(["disabled"]), label)
        self.click(matches[0])

    def tab(self, app, name):
        book = app.notebook
        index = [book.tab(t, "text") for t in book.tabs()].index(name)
        for x in range(5, book.winfo_width(), 5):
            if book.identify(x, 12) and book.index(f"@{x},12") == index:
                self.click(book, x, 12)
                self.assertEqual(book.index("current"), index)
                return
        self.fail("Unreachable tab " + name)

    def row(self, view, **values):
        matches = [
            key for key, row in view.rows.items() if all(row.get(k) == v for k, v in values.items())
        ]
        self.assertEqual(len(matches), 1, values)
        key = matches[0]
        tree = view.tree
        tree.see(key)
        self.settle()
        x, y, width, height = tree.bbox(key, "#1")
        self.click(tree, x + width // 2, y + height // 2)
        self.assertEqual(tree.selection(), (key,))
        return view.rows[key]

    def window(self, app, title):
        windows = [
            w
            for w in app.root.winfo_children()
            if isinstance(w, tk.Toplevel) and w.title() == title and w.winfo_viewable()
        ]
        self.assertEqual(len(windows), 1, title)
        return windows[0]

    def fill(self, widget, value):
        if widget.winfo_class() == "TCombobox":
            widget.current(list(widget["values"]).index(value))
        else:
            widget.delete(0, "end")
            widget.insert(0, str(value))

    def submit(self, app, form_title, **values):
        form = self.window(app, form_title)
        count = values.pop("question_count", None)
        for key, value in values.items():
            self.fill(form.form_widgets[key], value)
        if count:
            self.button(form, "Next →")
            wizard = next(w for w in form.winfo_children() if hasattr(w, "preview_button"))
            self.click(
                next(
                    w
                    for w in descendants(wizard)
                    if w.winfo_class() == "TRadiobutton" and w["value"] == "RANDOM"
                )
            )
            self.fill(wizard.count_entry, count)
            self.click(wizard.preview_button)
            self.assertIsNotNone(wizard.result, wizard.status.get())
            self.click(wizard.confirm_button)
        else:
            self.button(form, "Send to server")
        if form.winfo_exists():
            self.fail(form.form_error.get())

    def connect(self, username=None):
        root = tk.Tk()
        app = TestingApp(root, "127.0.0.1", self.port)
        self.apps.append(app)
        root.report_callback_exception = lambda kind, error, trace: self.errors.append(repr(error))
        self.settle()
        self.button(root, "Connect / reconnect")
        self.settle(lambda: app.connection.connected and not app.connect_button.instate(["disabled"]))
        if username:
            self.login(app, username, "Demo123!")
        return app

    def login(self, app, username, password):
        self.fill(app.username_entry, username)
        self.fill(app.password_entry, password)
        self.button(app.root, "Sign in")
        self.assertIsNotNone(app.user, app.status.get())
        self.assertEqual(app.user["username"], username)

    def test_register_change_password_and_sign_in_again(self):
        app = self.connect()
        self.button(app.root, "Register student account")
        self.submit(app, "Register student account", username="clickstudent", password="Demo123!")
        self.login(app, "clickstudent", "Demo123!")
        self.assertEqual(app.user["role"], "STUDENT")
        self.button(app.root, "Change password")
        form = self.window(app, "Change password")
        for key, value in dict(
            current_password="Demo123!", new_password="Changed123!", repeat="Mismatch"
        ).items():
            self.fill(form.form_widgets[key], value)
        self.button(form, "Send to server")
        self.assertIn("do not match", form.form_error.get())
        self.submit(app, "Change password", repeat="Changed123!")
        self.assertIsNone(app.user)
        self.login(app, "clickstudent", "Changed123!")
        self.button(app.root, "Sign out")
        self.assertIsNone(app.user)

    def finish(self, app):
        self.assertEqual(app.notebook.tab("current", "text"), "Current attempt")
        self.click(app.answer_radios[0])
        self.assertEqual(app.confirmed_answers[app.attempt_items[0]["question_id"]], "A")
        with patch("tkinter.messagebox.askyesno", return_value=True):
            self.button(app.root, "Submit attempt")
        self.assertEqual(app.current_attempt["status"], "FINALIZED")
        return self.window(app, "Server result — attempt " + str(app.current_attempt["id"]))

    def test_practice_revision_reload_and_history(self):
        app = self.connect("student1")
        self.tab(app, "Practice")
        self.button(app.root, "Start practice")
        self.submit(app, "Start practice", question_count=2)
        self.button(app.root, "Next →")
        self.click(app.answer_radios[1])
        self.button(app.root, "Clear answer")
        self.click(app.answer_radios[2])
        self.button(app.root, "Reload from server")
        self.assertEqual(app.confirmed_answers[app.attempt_items[1]["question_id"]], "C")
        self.button(app.root, "Next →")
        self.button(app.root, "← Previous")
        result = self.finish(app)
        self.assertTrue(result.result_data["feedback_visible"])
        self.assertEqual({a["choice"] for a in result.result_data["answers"]}, {"A", "C"})
        self.button(result, "Close")
        self.tab(app, "History")
        self.row(app.history_view, attempt_id=app.current_attempt["id"])
        self.button(app.root, "Review result")
        self.assertTrue(app.result_windows[app.current_attempt["id"]].score_visible)

    def test_public_membership_decisions_homework_and_release(self):
        teacher = self.connect("teacher")
        self.tab(teacher, "Classes")
        self.button(teacher.root, "Create class")
        self.submit(teacher, "Create class", name="Click Class", privacy="PUBLIC")
        self.button(self.window(teacher, "Class created — share ID / code as needed"), "Close")
        classroom = self.row(teacher.classes_view, name="Click Class")
        student = self.connect("student1")
        other = self.connect("student2")
        for app in (student, other):
            self.tab(app, "Classes")
            self.row(app.classes_view, id=classroom["id"])
            self.button(app.root, "Join selected class")
            self.submit(app, "Request class membership")
            self.button(self.window(app, "Membership response — check status"), "Close")
            self.row(app.classes_view, id=classroom["id"], member_status="PENDING")
        self.button(teacher.root, "Manage members")
        members = self.window(teacher, "Members — Click Class")
        view = next(w for w in descendants(members) if isinstance(w, RecordsView))
        self.row(view, username="student1", status="PENDING")
        self.button(members, "Approve selected membership")
        self.row(view, username="student1", status="ACTIVE")
        self.row(view, username="student2", status="PENDING")
        with patch("client.features.classes.messagebox.askyesno", return_value=True):
            self.button(members, "Reject request")
        self.assertEqual([r["username"] for r in view.rows.values()], ["student1"])
        self.button(members, "Close")
        self.tab(teacher, "Homework")
        self.button(teacher.root, "Publish homework")
        self.submit(
            teacher,
            "Publish homework to classes",
            title="Click homework",
            class_ids=classroom["id"],
            question_count=1,
            release_policy="MANUAL",
        )
        self.button(self.window(teacher, "Homework published"), "Close")
        homework = self.row(teacher.homeworks_view, title="Click homework")
        for app in (student, other):
            self.tab(app, "Homework")
            self.button(app.root, "Refresh homework")
        self.assertFalse(any(r["id"] == homework["id"] for r in other.homeworks_view.rows.values()))
        self.row(student.homeworks_view, id=homework["id"])
        self.button(student.root, "Start / resume selected")
        result = self.finish(student)
        self.assertFalse(result.score_visible)
        with patch("tkinter.messagebox.askyesno", return_value=True):
            self.button(teacher.root, "Release total scores")
        self.button(self.window(teacher, "Score release confirmed"), "Close")
        self.button(result, "Refresh result")
        self.assertTrue(result.score_visible)
        self.assertFalse(result.result_data["feedback_visible"])
