import datetime as dt
import math
from tkinter import messagebox

from client.widgets import RecordsView, actor_action, display_time


class ClassroomViews:
    def _class_tab(self):
        tab, tools = self._tab(
            "Classes",
            "Public requests require teacher approval. Private classes require a code; restricted classes require a teacher invitation.",
        )
        self.classes_view = RecordsView(
            tab, ("id", "name", "privacy", "owner_id", "member_status", "code")
        )
        self.classes_view.pack(fill="both", expand=True)
        self._button(tools, "Refresh classes", lambda: self._refresh("CLASS_LIST", self.classes_view))
        if self.user["role"] == "TEACHER":
            self._button(tools, "Create class", self.create_class)
            self._button(tools, "Manage members", self.class_members)
            self._button(tools, "Add student", self.add_student)
            self._button(
                tools,
                "Find student IDs",
                lambda: self.send(
                    "USERS_LIST",
                    success=lambda data: self.show_rows(
                        "Student accounts", data.get("items", []), ("id", "username")
                    ),
                ),
            )
        else:
            self._button(tools, "Join selected class", self.join_class)
            self._button(tools, "Leave class", self.leave_class)
            self._button(tools, "Join by ID / code", lambda: self.join_class(manual=True))
        self._refresh("CLASS_LIST", self.classes_view)

    @actor_action("CLASS_CREATE")
    def create_class(self):
        return self.show_form(
            "Create class",
            [
                ("name", "Class name", "str", "", True),
                ("description", "Description", "text", "", False),
                ("privacy", "Membership policy", ("PUBLIC", "PRIVATE", "RESTRICTED"), "PUBLIC", True),
            ],
            "CLASS_CREATE",
            lambda data: (
                self._refresh("CLASS_LIST", self.classes_view),
                self.show_details("Class created — share ID / code as needed", data),
            ),
        )

    @actor_action("CLASS_JOIN")
    def join_class(self, manual=False):
        row = None if manual else self._selected(self.classes_view)
        if not manual and row is None:
            return
        return self.show_form(
            "Request class membership",
            [
                ("class_id", "Class ID", "int", "" if row is None else str(row["id"]), True),
                ("code", "Class code (private class)", "str", "", False),
            ],
            "CLASS_JOIN",
            lambda data: (
                self._refresh("CLASS_LIST", self.classes_view),
                self.show_details("Membership response — check status", data),
            ),
        )

    @actor_action("CLASS_ADD")
    def add_student(self):
        row = self._selected(self.classes_view)
        if not row:
            return

        def loaded(data):
            students = {
                f"{item['id']} · {item['username']}": item["id"] for item in data.get("items", [])
            }
            if not students:
                self.status.set("No student accounts were returned by the server.")
                return

            def normalize(values):
                values["user_id"] = students[values["user_id"]]
                return values

            self.show_form(
                "Add student to " + row["name"],
                [("user_id", "Student account", tuple(students), next(iter(students)), True)],
                "CLASS_ADD",
                lambda result: self.show_details("Student added", result),
                fixed={"class_id": row["id"]},
                transform=normalize,
            )

        self.send("USERS_LIST", success=loaded)

    @actor_action("CLASS_MEMBERS")
    def class_members(self):
        row = self._selected(self.classes_view)
        if not row:
            return

        def loaded(data):
            window, view, tools = self.show_rows(
                "Members — " + row["name"],
                data.get("items", []),
                ("user_id", "username", "status", "joined_at"),
                return_widgets=True,
            )

            def approve():
                member = self._selected(view)
                if member:
                    self.send(
                        "CLASS_APPROVE",
                        {"class_id": row["id"], "user_id": member["user_id"]},
                        lambda _: (
                            self._refresh("CLASS_MEMBERS", view, {"class_id": row["id"]})
                            if window.winfo_exists()
                            else None
                        ),
                    )

            self._button(tools, "Approve selected membership", approve)
            self.membership_buttons(window, view, row, tools)

        self.send("CLASS_MEMBERS", {"class_id": row["id"]}, loaded)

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
