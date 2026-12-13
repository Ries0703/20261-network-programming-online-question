"""Mapped Tk windows, real widget events and a C/TCP server. Optional Windows captures."""

import re
from unittest.mock import patch

import test_gui_live as gui
from api_client import ServerCase


class RoomClicks(ServerCase):
    pump = gui.TkServerCase.pump
    idle = gui.TkServerCase.idle
    close_apps = gui.TkServerCase.close_apps
    form = gui.TkServerCase.form
    fill = gui.TkServerCase.fill

    def setUp(self):
        super().setUp()
        self.setup_windows()

    def setup_windows(self):
        self.apps = []
        self.callback_errors = []
        self.addCleanup(self.close_apps)

    def snapshot(self, widget, name):
        widget.update()
        self.assertTrue(widget.winfo_ismapped())
        self.assertFalse(self.callback_errors)

    def tab(self, app, name):
        app.root.lift()
        app.root.update()
        nb = app.notebook
        index = next(i for i, t in enumerate(nb.tabs()) if nb.tab(t, "text") == name)
        for x in range(5, nb.winfo_width(), 4):
            try:
                if nb.index("@%d,10" % x) == index:
                    self.click(nb, x + 4, 10)
                    self.assertEqual(nb.index("current"), index)
                    return
            except gui.tk.TclError:
                continue
        self.fail("Missing visible tab " + name)

    def find(self, parent, name):
        def walk(w):
            for child in w.winfo_children():
                if isinstance(child, gui.tk.Toplevel):
                    continue
                if child.winfo_class() == "TButton" and child.cget("text") == name:
                    yield child
                yield from walk(child)

        parent.update()
        return next(x for x in walk(parent) if x.winfo_ismapped())

    def click(self, widget, x=None, y=None):
        widget.update()
        self.assertTrue(widget.winfo_ismapped(), str(widget))
        x = x or widget.winfo_width() // 2
        y = y or widget.winfo_height() // 2
        for event in ("<Enter>", "<ButtonPress-1>", "<ButtonRelease-1>"):
            widget.event_generate(event, x=x, y=y)
            widget.update()

    def press(self, parent, name):
        self.click(self.find(parent, name))

    def login(self, name):
        root = gui.tk.Tk()
        app = gui.TestingApp(root, "127.0.0.1", self.port)
        self.apps.append(app)
        root.report_callback_exception = lambda kind, error, tb: self.callback_errors.append(str(error))
        root.geometry("1000x680+10+10")
        self.press(root, "Connect / reconnect")
        self.pump(lambda: app.connection.connected and str(app.connect_button["state"]) == "normal")
        app.username_entry.insert(0, name)
        app.password_entry.insert(0, "Demo123!")
        self.press(root, "Sign in")
        self.pump(lambda: app.user and not app.pending)
        return app

    def test_visible_room_save_release_and_admin_trace(self):
        admin, teacher, student = [self.login(n) for n in ("admin", "teacher", "student1")]
        self.tab(teacher, "Rooms")
        self.press(teacher.root, "Create room")
        f = self.form(teacher, "Create room")
        self.fill(f, title="UI workshop", duration_seconds=120, capacity=2, privacy="PUBLIC")
        self.snapshot(f, "01-create")
        self.press(f, "Next →")
        wizard = next(w for w in f.winfo_children() if hasattr(w, "preview_button"))
        self.pump(lambda: bool(wizard.rows))
        wizard.mode.set("CUSTOM")
        tid = next(iter(wizard.topics))
        wizard.cells[tid]["easy"].set("8")
        self.click(wizard.preview_button)
        self.idle()
        self.assertIn("missing", wizard.status.get())
        self.snapshot(wizard, "01c-shortage")
        wizard.mode.set("RANDOM")
        wizard.count.set(6)
        self.click(wizard.preview_button)
        self.pump(lambda: wizard.result is not None)
        self.snapshot(wizard, "01d-random")
        wizard.mode.set("BALANCED")
        wizard.count.set(6)
        self.click(wizard.preview_button)
        self.pump(lambda: wizard.result is not None)
        self.snapshot(wizard, "01b-balanced")
        self.click(wizard.confirm_button)
        self.pump(lambda: teacher.room_windows and not teacher.pending)
        rid, watch = next(iter(teacher.room_windows.items()))
        self.assertTrue(self.find(watch, "Start room").instate(["disabled"]))
        self.tab(student, "Rooms")
        self.press(student.root, "Refresh rooms")
        self.idle()
        view = student.rooms_view
        iid = next(i for i, r in view.rows.items() if r["id"] == rid)
        view.tree.see(iid)
        view.tree.update()
        x, y, w, h = view.tree.bbox(iid, "title")
        self.click(view.tree, x + 10, y + h // 2)
        self.snapshot(student.root, "02-join")
        self.press(student.root, "Join selected")
        self.pump(lambda: rid in student.room_windows and len(watch.room_view.rows) == 1)
        self.assertEqual(next(iter(watch.room_view.rows.values()))["username"], "student1")
        watch.lift()
        self.snapshot(watch, "03-roster")
        self.press(watch, "Start room")
        self.pump(lambda: student.current_attempt and student.attempt_items)
        self.assertEqual(student.notebook.select(), str(student.attempt_tab))
        student.root.lift()
        for letter, radio in zip("AB", student.answer_radios):
            self.click(radio)
            self.pump(
                lambda: student.confirmed_answers.get(student.attempt_items[0]["question_id"]) == letter
            )
        self.assertIn("B", student.answer_status.get())
        canvas = student.question_text.canvas
        last = student.answer_radios[-1]
        self.assertLessEqual(
            last.winfo_rooty() + last.winfo_height(), canvas.winfo_rooty() + canvas.winfo_height()
        )
        self.snapshot(student.root, "04-answer")
        trace = re.findall(r"ANSWER_SET OK.*?trace #(\d+)", student.log.get("1.0", "end"))[-1]
        self.press(student.root, "Next →")
        self.assertEqual(student.question_index, 1)
        self.press(student.root, "← Previous")
        self.assertEqual(student.answer_choice.get(), "B")
        with patch("tkinter.messagebox.askyesno", return_value=True):
            self.press(student.root, "Submit attempt")
        aid = student.current_attempt["id"]
        self.pump(lambda: aid in student.result_windows)
        result = student.result_windows[aid]
        self.assertFalse(result.score_visible)
        self.snapshot(result, "05-hidden")
        self.tab(teacher, "Rooms")
        teacher.rooms_view.tree.selection_set(
            next(i for i, row in teacher.rooms_view.rows.items() if row["id"] == rid)
        )
        with patch("tkinter.messagebox.askyesno", return_value=True):
            self.press(teacher.root, "End room")
        self.pump(lambda: result.score_visible)
        self.assertEqual(result.result_data["attempt"]["end_reason"], "MANUAL")
        self.snapshot(result, "06-released")
        self.tab(student, "Statistics")
        self.press(student.root, "Refresh statistics")
        self.idle()
        self.snapshot(student.root, "07-statistics")
        self.tab(admin, "Activity log")
        self.press(admin.root, "Request traces")
        self.idle()
        w = next(x for x in admin.root.winfo_children() if hasattr(x, "trace_view"))
        w.trace_fields["trace_id"].insert(0, trace)
        self.press(w, "Search")
        self.idle()
        self.assertEqual(len(w.trace_view.rows), 1)
        row = next(iter(w.trace_view.rows.values()))
        self.assertEqual(
            (row["id"], row["user_id"], row["command"], row["result"]),
            (int(trace), student.user["id"], "ANSWER_SET", "OK"),
        )
        self.snapshot(w, "08-trace")
        self.press(w, "Reset")
        self.idle()
        self.assertGreater(len(w.trace_view.rows), 1)
        self.assertFalse(self.callback_errors)
