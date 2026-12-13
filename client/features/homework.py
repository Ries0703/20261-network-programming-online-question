import datetime as dt
import math
from tkinter import messagebox

from client.shared.widgets import RecordsView, actor_action, display_time


class HomeworkViews:
    def _homework_tab(self):
        tab, tools = self._tab(
            "Homework",
            "The server checks assignment, opening time, deadline and quota. A late start may shorten your attempt; total scores and feedback follow release rules.",
        )
        self.homeworks_view = RecordsView(
            tab,
            (
                "id",
                "title",
                "status",
                "question_count",
                "duration_seconds",
                "opens_at",
                "due_at",
                "quota",
                "release_policy",
            ),
        )
        self.homeworks_view.pack(fill="both", expand=True)
        self._button(
            tools, "Refresh homework", lambda: self._refresh("HOMEWORK_LIST", self.homeworks_view)
        )
        if self.user["role"] == "TEACHER":
            self._button(tools, "Publish homework", self.create_homework)
            self._button(tools, "Class results", self.homework_results)
            self._button(tools, "Release total scores", self.release_homework)
        else:
            self._button(tools, "Start / resume selected", self.start_homework)
        self._button(
            tools,
            "View selected",
            lambda: self.show_selected_details(self.homeworks_view, "Homework details"),
        )
        self._refresh("HOMEWORK_LIST", self.homeworks_view)

    @actor_action("HOMEWORK_CREATE")
    def create_homework(self):
        now = dt.datetime.now()
        self._with_topic_form(
            "Publish homework to classes",
            [
                ("title", "Homework title", "str", "", True),
                ("class_ids", "Target class IDs (comma separated; see Classes)", "ids", "", True),
                ("duration_seconds", "Attempt duration in seconds", "int", "600", True),
                (
                    "opens_at",
                    "Opens (local YYYY-MM-DD HH:MM)",
                    "time",
                    now.strftime("%Y-%m-%d %H:%M"),
                    True,
                ),
                (
                    "due_at",
                    "Due (local YYYY-MM-DD HH:MM)",
                    "time",
                    (now + dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M"),
                    True,
                ),
                ("quota", "Maximum attempts per student", "int", "1", True),
                ("grade_policy", "Representative score", ("FIRST", "LATEST", "BEST"), "FIRST", True),
                (
                    "release_policy",
                    "Total score release",
                    ("AFTER_CLOSE", "MANUAL"),
                    "AFTER_CLOSE",
                    True,
                ),
            ],
            "HOMEWORK_CREATE",
            lambda data: (
                self._refresh("HOMEWORK_LIST", self.homeworks_view),
                self.show_details("Homework published", data),
            ),
            note="Publishing immediately assigns eligible students in the target classes. Times use this computer’s local timezone. Feedback stays closed until the due time.",
        )

    @actor_action("HOMEWORK_START")
    def start_homework(self):
        row = self._selected(self.homeworks_view)
        if not row:
            return
        if row.get("own_attempt_id"):
            self.open_attempt(row["own_attempt_id"])
            return

        def checked(data):
            # So hạn nộp với giờ server để cảnh báo nếu người học không còn đủ thời lượng.
            server_time = data.get("server_time")
            if type(server_time) not in (int, float) or not math.isfinite(server_time):
                self.status.set("Server time is unavailable. Refresh and retry; no attempt was started.")
                return
            remaining, duration = row["due_at"] - server_time, row["duration_seconds"]
            if 0 < remaining < duration:
                if not messagebox.askyesno(
                    "Shortened homework attempt",
                    f"Only {math.ceil(remaining)} seconds remain until the due time: {display_time(row['due_at'])}.\n"
                    f"The normal duration is {duration} seconds. This attempt will end at the due time.\n\n"
                    "Start now? The server will check the deadline again before creating the attempt.",
                    parent=self.root,
                ):
                    self.status.set(
                        "Start cancelled. No attempt was started and no attempt quota was used."
                    )
                    return
            self.send(
                "HOMEWORK_START",
                {"assessment_id": self._id(row)},
                lambda result: self.open_attempt(result["attempt_id"]),
            )

        self.send("PING", success=checked)

    @actor_action("HOMEWORK_RESULTS")
    def homework_results(self):
        row = self._selected(self.homeworks_view)
        if row:
            self.send(
                "HOMEWORK_RESULTS",
                {"assessment_id": self._id(row)},
                lambda data: self.show_result_rows("Teacher class results — " + row["title"], data),
            )

    @actor_action("HOMEWORK_RELEASE")
    def release_homework(self):
        row = self._selected(self.homeworks_view)
        if row and messagebox.askyesno(
            "Release total scores",
            "Release total scores for “"
            + row["title"]
            + "” now?\nQuestion feedback stays closed until the due time.",
            parent=self.root,
        ):
            self.send(
                "HOMEWORK_RELEASE",
                {"assessment_id": self._id(row)},
                lambda data: self.show_details("Score release confirmed", data),
            )
