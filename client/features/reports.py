import math
import tkinter as tk
from tkinter import ttk

from client.shared.widgets import RecordsView, actor_action


class ReportViews:
    def _history_tab(self):
        teacher = self.user["role"] == "TEACHER"
        description = (
            "Read-only student results in your managed assessment scope. Scores and feedback follow server release rules."
            if teacher
            else "Your attempts and server-permitted results. Resume your active attempts; hidden scores remain blank."
        )
        tab, tools = self._tab("Student results" if teacher else "History", description)
        self.history_view = RecordsView(
            tab,
            (
                "attempt_id",
                "user_id",
                "title",
                "mode",
                "status",
                "score",
                "started_at",
                "finalized_at",
                "end_reason",
            ),
        )
        self.history_view.pack(fill="both", expand=True)
        self._button(tools, "Refresh history", lambda: self._refresh("HISTORY", self.history_view))
        if self.user["role"] == "STUDENT":
            self._button(tools, "Resume active attempt", self.resume_history)
        self._button(tools, "Review result", self.history_result)
        self._refresh("HISTORY", self.history_view)

    @actor_action("ATTEMPT_GET")
    def resume_history(self):
        row = self._selected(self.history_view)
        if row:
            if row.get("user_id") != self.user["id"]:
                self.status.set("Use Review result for another learner’s attempt in your Teacher scope.")
                return
            self.open_attempt(row.get("attempt_id", row.get("id")))

    @actor_action("HISTORY")
    def history_result(self):
        row = self._selected(self.history_view)
        if row:
            self.review_result(row.get("attempt_id", row.get("id")))

    def _statistics_tab(self):
        teacher = self.user["role"] == "TEACHER"
        scope = (
            "Across learners in your own rooms and homework assignments."
            if teacher
            else "Your practice, room and homework attempts."
        )
        tab, tools = self._tab(
            "Class statistics" if teacher else "Statistics",
            scope
            + " Averages and accuracy use the selected homework grade. Recent scores include retries.",
        )
        self._button(tools, "Refresh statistics", self.refresh_statistics)
        self.statistics_summary = tk.StringVar(
            self.root, value="Refresh to load statistics from the server."
        )
        ttk.Label(tab, textvariable=self.statistics_summary, wraplength=1000, style="Title.TLabel").pack(
            anchor="w", pady=10
        )
        self._button(
            tools,
            "Recent scores",
            lambda: self.show_rows(
                "Recent scores (newest first)",
                (self.stats_data or {}).get("recent", []),
                ("id", "mode", "finalized_at", "score"),
            ),
        )
        self.stats_canvas = tk.Canvas(
            tab, background="white", highlightthickness=1, highlightbackground="#d3dce5", height=350
        )
        scroll = ttk.Scrollbar(tab, orient="vertical", command=self.stats_canvas.yview)
        scroll.pack(side="right", fill="y")
        self.stats_canvas.configure(yscrollcommand=scroll.set)
        self.stats_canvas.pack(fill="both", expand=True)
        self.stats_data = None
        self.stats_canvas.bind("<Configure>", lambda _: self.draw_statistics())

    @actor_action("STATISTICS")
    def refresh_statistics(self):
        def loaded(data):
            self.stats_data = data

            def number(key):
                value = data.get(key)
                return (
                    "Unavailable"
                    if value is None
                    else str(round(value, 2))
                    if isinstance(value, float)
                    else str(value)
                )

            self.statistics_summary.set(
                "Completed attempts: "
                + number("completed_attempts")
                + "    Homework: "
                + number("completed_homework")
                + "\nAverage score: "
                + number("average_score")
                + "    Highest score: "
                + number("highest_score")
                + "    Accuracy (%): "
                + number("accuracy")
            )
            self.draw_statistics()

        self.send("STATISTICS", success=loaded)

    def draw_statistics(self):
        # Điểm 0 vẫn cần vẽ. Giá trị bị ẩn hoặc chưa có dữ liệu thì bỏ qua.
        if not getattr(self, "stats_canvas", None) or not self.stats_canvas.winfo_exists():
            return
        canvas = self.stats_canvas
        canvas.delete("all")
        if self.stats_data is None:
            return
        width = max(canvas.winfo_width(), 320)
        heading = dict(anchor="nw", font=("Segoe UI", 12, "bold"), fill="#24374b")
        canvas.create_text(16, 10, text="Recent scores · oldest to newest", **heading)
        recent = [
            row for row in reversed(self.stats_data.get("recent", [])) if row.get("score") is not None
        ]
        if recent:
            left, right = 55, width - 32
            for tick in (0, 50, 100):
                y = 180 - tick * 1.2
                canvas.create_line(left, y, right, y, fill="#e4eaf0")
                canvas.create_text(left - 8, y, text=str(tick), anchor="e", fill="#52677d")
            step = (right - left) / max(1, len(recent) - 1)
            stride = max(1, math.ceil(55 / step))
            previous = None
            for index, row in enumerate(recent):
                x = left + index * step
                y = 180 - row["score"] * 1.2
                if previous:
                    canvas.create_line(*previous, x, y, fill="#2673a8", width=2)
                canvas.create_oval(x - 4, y - 4, x + 4, y + 4, fill="#2673a8", outline="")
                if (len(recent) - 1 - index) % stride == 0:
                    canvas.create_text(x, y - 15, text=f"{row['score']:.1f}", fill="#24374b")
                    canvas.create_text(x, 198, text=f"#{row['id']}", fill="#52677d")
                previous = (x, y)
            top = 224
        else:
            canvas.create_text(16, 52, anchor="w", text="No visible scores yet.", fill="#52677d")
            top = 80

        canvas.create_text(16, top, text="Accuracy by topic", **heading)
        top += 40
        topics = [row for row in self.stats_data.get("by_topic", []) if row.get("accuracy") is not None]
        if not topics:
            canvas.create_text(
                16, top, anchor="nw", text="No released topic statistics yet.", fill="#52677d"
            )
            top += 30
        left, right = min(280, width * 0.36), width - 86
        for row in topics:
            label = canvas.create_text(
                16,
                top,
                anchor="nw",
                width=left - 28,
                fill="#24374b",
                text=row.get("name") or str(row.get("topic_id")),
            )
            bottom = canvas.bbox(label)[3]
            y = (top + bottom) / 2
            value = row["accuracy"]
            canvas.create_rectangle(left, y - 7, right, y + 7, fill="#e4eaf0", outline="")
            canvas.create_rectangle(
                left, y - 7, left + (right - left) * value / 100, y + 7, fill="#2673a8", outline=""
            )
            canvas.create_text(right + 10, y, anchor="w", text=f"{value:.1f}%", fill="#24374b")
            top = bottom + 14
        canvas.configure(scrollregion=(0, 0, width, top + 10))

    def _notifications_tab(self):
        tab, tools = self._tab(
            "Notifications",
            "Persisted server notifications for room state, question review and assessment updates.",
        )
        self.notifications_view = RecordsView(tab, ("id", "event", "created_at", "data"))
        self.notifications_view.pack(fill="both", expand=True)
        self._button(
            tools,
            "Refresh notifications",
            lambda: self._refresh("NOTIFICATIONS_LIST", self.notifications_view),
        )
        self.notifications_view.empty.configure(text="Click Refresh notifications to load your inbox.")
        self._refresh("NOTIFICATIONS_LIST", self.notifications_view)
        self._button(
            tools,
            "View selected",
            lambda: self.show_selected_details(self.notifications_view, "Notification"),
        )
