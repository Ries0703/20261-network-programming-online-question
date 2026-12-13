"""Exercise the room wizard against the C server using mapped Tk controls."""

import unittest

import test_gui_clicks as gui
from api_client import ServerCase


@unittest.skipIf(gui.tk is None, "Tk is unavailable")
class BlueprintClicks(ServerCase):
    def setUp(self):
        try:
            probe = gui.tk.Tk()
        except gui.tk.TclError as error:
            self.skipTest(str(error))
        probe.update_idletasks()
        probe.destroy()
        super().setUp()
        self.ui = gui.GuiClickTests()
        self.ui.port = self.port
        self.ui.apps, self.ui.errors = [], []
        self.addCleanup(self.ui.close_windows)
        self.teacher = self.ui.connect("teacher")
        self.ui.tab(self.teacher, "Rooms")
        self.ui.button(self.teacher.root, "Create room")
        self.form = self.ui.window(self.teacher, "Create room")
        self.assertTrue({"question_count", "topic_id", "difficulty"}.isdisjoint(self.form.form_widgets))
        self.ui.fill(self.form.form_widgets["title"], "Blueprint workshop")
        self.ui.button(self.form, "Next →")

    def wizard(self, parent):
        from client.features.blueprint import BlueprintWindow

        windows = [
            w for w in parent.winfo_children() if isinstance(w, BlueprintWindow) and w.winfo_viewable()
        ]
        self.assertEqual(len(windows), 1)
        self.assertEqual(len(windows[0].topics), 3, windows[0].status.get())
        return windows[0]

    def mode(self, window, value):
        radio = next(
            w
            for w in gui.descendants(window)
            if w.winfo_class() == "TRadiobutton" and w["value"] == value
        )
        self.ui.click(radio)
        self.assertEqual(window.mode.get(), value)
        self.assertTrue(window.confirm_button.instate(["disabled"]))

    def preview(self, window):
        self.ui.click(window.preview_button)
        self.assertFalse(window.confirm_button.instate(["disabled"]), window.status.get())

    def test_back_balanced_create_and_random_edit(self):
        w = self.wizard(self.form)
        self.ui.click(w.back_button)
        self.assertTrue(self.form.winfo_viewable())
        self.assertEqual(self.form.form_widgets["title"].get(), "Blueprint workshop")
        self.assertFalse(self.teacher.room_windows)
        self.ui.button(self.form, "Next →")
        w = self.wizard(self.form)
        self.assertEqual(w.mode.get(), "BALANCED")
        w.percent["EASY"].set("39")
        self.ui.click(w.preview_button)
        self.assertIn("100%", w.status.get())
        self.assertTrue(w.confirm_button.instate(["disabled"]))
        w.percent["EASY"].set("40")
        self.preview(w)
        self.assertEqual(
            [sum(row[k] for row in w.result["blueprint"]) for k in ("easy", "medium", "hard")], [2, 2, 1]
        )
        self.ui.click(w.confirm_button)
        self.ui.settle(lambda: bool(self.teacher.room_windows))
        (room,) = self.teacher.room_windows.values()
        self.assertEqual(room.room_data["room"]["status"], "WAITING")
        self.assertEqual(room.room_data["selection"], w.result)
        self.ui.button(room, "Edit blueprint")
        w = self.wizard(room)
        self.mode(w, "RANDOM")
        self.ui.fill(w.count_entry, 2)
        for level in ("MEDIUM", "HARD"):
            self.ui.click(
                next(c for c in gui.descendants(w.options["RANDOM"]) if c["text"] == level.title())
            )
        self.preview(w)
        self.ui.click(w.confirm_button)
        self.ui.settle(lambda: room.room_data["room"]["question_count"] == 2)
        self.assertEqual(room.room_data["selection"], w.result)
        self.ui.button(room, "Edit blueprint")
        w = self.wizard(room)
        self.assertEqual((w.mode.get(), w.count.get()), ("RANDOM", "2"))
        self.assertEqual([k for k, v in w.difficulties.items() if v.get()], ["EASY"])

    def test_custom_shortage_recovery_and_preview_invalidation(self):
        w = self.wizard(self.form)
        self.mode(w, "CUSTOM")
        topic = next(iter(w.topics))
        entry = w.entries[topic, "easy"]
        self.ui.fill(entry, 4)
        self.ui.click(w.preview_button)
        self.assertIn(w.rows[topic]["name"], w.status.get())
        self.assertIn("EASY", w.status.get())
        self.assertIn("requested 4, available 3, missing 1", w.status.get())
        self.assertTrue(w.message.winfo_viewable())
        self.assertTrue(str(w.labels[topic, "easy"]["foreground"]))
        self.assertTrue(w.confirm_button.instate(["disabled"]))
        self.ui.fill(entry, 3)
        self.preview(w)
        self.ui.fill(entry, 1)
        self.assertTrue(w.confirm_button.instate(["disabled"]))
        self.preview(w)
        self.assertEqual(w.result["blueprint"], [dict(topic_id=topic, easy=1, medium=0, hard=0)])
        self.ui.click(w.confirm_button)
        self.ui.settle(lambda: bool(self.teacher.room_windows))
        (room,) = self.teacher.room_windows.values()
        self.assertEqual(room.room_data["room"]["question_count"], 1)
        self.assertEqual(room.room_data["selection"], w.result)
