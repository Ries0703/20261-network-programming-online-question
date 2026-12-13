from tkinter import ttk

from client.shared.widgets import actor_action


class PracticeViews:
    def _practice_tab(self):
        tab, tools = self._tab(
            "Practice",
            "Personal practice uses approved questions from the server. Leave duration empty for an untimed attempt; timed attempts follow the server deadline.",
        )
        self._button(tools, "Start practice", self.start_practice)
        self._button(tools, "View topics", self.show_topics)
        ttk.Label(
            tab,
            text="Resume your active practice from History.\nAnswers save automatically after each selection and need a server confirmation.\nOnly untimed practice can be abandoned without a score.",
            wraplength=950,
        ).pack(anchor="w", pady=22)

    @actor_action("PRACTICE_START")
    def start_practice(self):
        self._with_topic_form(
            "Start practice",
            [
                ("title", "Practice title (optional)", "str", "", False),
                ("duration_seconds", "Duration in seconds (empty = untimed)", "int", "", False),
            ],
            "PRACTICE_START",
            lambda data: self.open_attempt(data["attempt_id"]),
        )
