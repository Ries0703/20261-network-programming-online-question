"""Exercise statistics and reports with server-shaped fixtures on a real Tk canvas."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class StatisticsTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
            from tkinter import ttk
        except ImportError as error:
            self.skipTest(str(error))
        from client.app import TestingApp

        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.withdraw()
        self.addCleanup(root.destroy)
        self.app = TestingApp.__new__(TestingApp)
        self.app.root = root
        self.app.user = {"role": "TEACHER"}
        self.app.notebook = ttk.Notebook(root)
        self.app._can = lambda command: command == "STATISTICS"
        self.app._statistics_tab()

    def render(self, data):
        self.app.send = lambda command, success: success(data)
        self.app.refresh_statistics()
        canvas = self.app.stats_canvas
        return [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]

    def test_recent_order_all_topics_and_refresh_without_grades(self):
        labels = self.render(
            {
                "recent": [{"id": 9, "score": 0}, {"id": 8, "score": 100}],
                "by_topic": [{"name": f"Topic {i}", "accuracy": 50} for i in range(25)],
            }
        )
        self.assertLess(labels.index("#8"), labels.index("#9"))
        self.assertIn("0.0", labels)
        self.assertIn("Topic 24", labels)
        self.assertGreater(float(self.app.stats_canvas["scrollregion"].split()[-1]), 350)
        labels = self.render({"recent": [], "by_topic": [], "average_score": None})
        self.assertNotIn("#9", labels)
        self.assertNotIn("Topic 24", labels)
        self.assertIn("No visible scores yet.", labels)
        self.assertIn("Average score: Unavailable", self.app.statistics_summary.get())

    def report(self, data):
        from client.shared.widgets import RecordsView

        window = self.app.show_result_rows("Results", data)
        widgets = window.winfo_children()[0].winfo_children()
        view = next(widget for widget in widgets if isinstance(widget, RecordsView))
        labels = [widget["text"] for widget in widgets if widget.winfo_class() == "TLabel"]
        return view.tree, " ".join(labels)

    def test_homework_selected_grade_and_summary(self):
        tree, labels = self.report(
            {
                "assessment": {"grade_policy": "BEST"},
                "summary": {"required": 2, "mean_score": 75},
                "items": [
                    {"representative_grade": {"score": 75, "ordinal": 2}},
                    {"representative_grade": None},
                ],
            }
        )
        self.assertIn("BEST", labels)
        self.assertIn("Mean Score: 75", labels)
        self.assertEqual("75", tree.set("0", "score"))
        self.assertEqual("2", tree.set("0", "ordinal"))
        self.assertEqual("\u2014", tree.set("1", "score"))

    def test_room_fields_and_withheld_scores(self):
        tree, _ = self.report(
            {
                "items": [
                    {
                        "id": 8,
                        "username": "learner",
                        "end_reason": "TIMEOUT",
                        "correct_count": 4,
                        "valid_count": 5,
                    },
                    {"id": 9},
                ]
            }
        )
        for field, value in [
            ("username", "learner"),
            ("attempt_id", "8"),
            ("end_reason", "TIMEOUT"),
            ("correct_count", "4"),
            ("valid_count", "5"),
        ]:
            self.assertEqual(value, tree.set("0", field))
        self.assertEqual("\u2014", tree.set("1", "score"))
