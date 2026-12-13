"""Measure mapped Tk widgets under xvfb-run, without a server."""

import unittest


class DisplayTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
        except ImportError as exc:
            self.skipTest(str(exc))
        from client.app import TestingApp

        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.app = TestingApp(self.root)
        self.addCleanup(self.app.close)
        self.app.send = lambda *args, **kwargs: None
        self.root.update()

    def check_controls(self, widget):
        for child in widget.winfo_children():
            if child.winfo_class() == "TNotebook":
                continue
            if child.winfo_class() in ("TButton", "Treeview", "TEntry", "TCombobox"):
                name = (
                    str(child)
                    + " "
                    + str(child.cget("text") if child.winfo_class() == "TButton" else "")
                )
                self.assertTrue(child.winfo_viewable(), name)
                self.assertLessEqual(child.winfo_x() + child.winfo_width(), widget.winfo_width(), name)
                self.assertLessEqual(child.winfo_y() + child.winfo_height(), widget.winfo_height(), name)
                if child.winfo_class() == "TButton":
                    self.assertGreaterEqual(child.winfo_width(), child.winfo_reqwidth(), name)
                    self.assertGreaterEqual(child.winfo_height(), child.winfo_reqheight(), name)
                if child.winfo_class() == "Treeview":
                    self.assertGreaterEqual(child.winfo_height(), 80, name)
            self.check_controls(child)

    def test_role_screens(self):
        root, app = self.root, self.app
        self.assertLessEqual(root.winfo_height(), root.winfo_screenheight() - 90)
        self.assertLessEqual(root.winfo_width(), root.winfo_screenwidth() - 36)
        tabs = app.notebook
        for role in (None, "ADMIN", "TEACHER", "STUDENT"):
            if role:
                app._authenticated({"user": {"id": 1, "role": role, "username": "Display"}})
            for size in ("988x630", "1180x678", "900x600"):
                root.geometry(size)
                root.update()
                self.check_controls(root)
                for index, tab in enumerate(tabs.tabs()):
                    with self.subTest(role=role, size=size, tab=tabs.tab(tab, "text")):
                        tabs.select(tab)
                        root.update()
                        self.assertTrue(
                            any(
                                tabs.index(f"@{x},10") == index
                                for x in range(5, tabs.winfo_width(), 5)
                                if tabs.identify(x, 10)
                            )
                        )
                        self.check_controls(tabs.nametowidget(tab))

    def test_long_attempt_and_dialogs(self):
        app = self.app
        self.root.geometry("988x630")
        app._authenticated({"user": {"id": 1, "role": "STUDENT", "username": "Display"}})
        app.notebook.select(app.attempt_tab)
        app.current_attempt = {"id": 2, "status": "ACTIVE"}
        app.attempt_items = [
            {
                "question_id": 3,
                "prompt": "Question " * 600,
                "choices": {letter: "Answer " * 90 for letter in "ABCD"},
            }
        ]
        app._render_question()
        self.root.update()
        self.check_controls(app.attempt_tab)
        canvas = app.question_text.canvas
        self.assertGreater(canvas.winfo_height(), 80)
        self.assertLess(canvas.yview()[1], 1)
        canvas.yview_moveto(1)
        self.root.update()
        last = app.answer_radios[-1]
        self.assertLessEqual(
            last.winfo_rooty() + last.winfo_height(), canvas.winfo_rooty() + canvas.winfo_height()
        )
        app._render_question()
        self.assertEqual(canvas.yview()[0], 0)
        fields = [(str(i), "Question", "text", "", True) for i in range(15)]
        form = app.show_form("Question", fields, "QUESTION_CREATE", None, note="Instructions " * 500)
        rows, _, tools = app.show_rows("Members", [], ("id", "name"), return_widgets=True)
        for i in range(6):
            app._button(tools, f"Membership action {i}", lambda: None)
        details = app.show_details("Question", {"prompt": "Question " * 600})
        self.root.update()
        for dialog in (form, rows, details):
            self.assertLessEqual(dialog.winfo_height(), self.root.winfo_screenheight() - 90)
            self.check_controls(dialog)
        self.assertGreater(len({button.winfo_y() for button in tools.winfo_children()}), 1)
        last_field = form.form_widgets["14"]
        last_field.focus_force()
        self.root.update()
        viewport = last_field.master.master
        self.assertGreaterEqual(last_field.winfo_rooty(), viewport.winfo_rooty())
        self.assertLessEqual(
            last_field.winfo_rooty() + last_field.winfo_height(),
            viewport.winfo_rooty() + viewport.winfo_height(),
        )
