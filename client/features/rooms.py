import tkinter as tk
from tkinter import messagebox, ttk

from client.shared.widgets import RecordsView, actor_action, display_time


class RoomViews:
    def _room_tab(self):
        description = (
            "Organize rooms, monitor participants and review results for your assessments."
            if self.user["role"] == "TEACHER"
            else "Join waiting rooms or create a personal room. Personal room owners can start, end and review their own room."
        )
        tab, tools = self._tab("Rooms", description)
        self.rooms_view = RecordsView(
            tab,
            (
                "id",
                "title",
                "status",
                "member_count",
                "capacity",
                "privacy",
                "owner_id",
                "question_count",
                "duration_seconds",
                "deadline_at",
            ),
        )
        self.rooms_view.pack(fill="both", expand=True)
        for key, label, width in [
            ("member_count", "Joined", 75),
            ("capacity", "Capacity", 84),
            ("title", "Room", 180),
            ("question_count", "Questions", 95),
            ("duration_seconds", "Seconds", 85),
            ("owner_id", "Owner ID", 85),
            ("privacy", "Visibility", 110),
            ("status", "Status", 110),
        ]:
            self.rooms_view.tree.heading(key, text=label)
            self.rooms_view.tree.column(key, width=width, minwidth=width)
        actions = [
            ("Refresh rooms", lambda: self._refresh("ROOM_LIST", self.rooms_view)),
            ("Create room", self.create_room),
            ("Join selected", self.join_room),
            ("Join by ID / code", lambda: self.join_room(manual=True)),
            ("Open / status", self.room_detail),
            ("Start room", lambda: self.room_action("ROOM_START")),
            ("End room", lambda: self.room_action("ROOM_END")),
        ]
        if self.user["role"] == "TEACHER":
            actions = [(label, action) for label, action in actions if not label.startswith("Join")]
        for label, action in actions:
            self._button(tools, label, action)
        self._refresh("ROOM_LIST", self.rooms_view)

    @actor_action("ROOM_CREATE")
    def create_room(self):
        fields = [
            ("title", "Room title", "str", "", True),
            ("duration_seconds", "Duration in SECONDS (120 = 2 minutes)", "int", "600", True),
            ("privacy", "Room visibility", ("PUBLIC", "PRIVATE", "RESTRICTED"), "PUBLIC", True),
            ("access_code", "Access code (private; empty = server generated)", "str", "", False),
            ("capacity", "Participant capacity", "int", "20", True),
        ]

        def created(data):
            self._refresh("ROOM_LIST", self.rooms_view)
            self.room_detail(data["assessment_id"])
            self.status.set(
                "Room created. Students join before you start it. Open / status shows the participant list."
            )

        if self.user["role"] == "TEACHER":

            def classes_loaded(data):
                choices = {
                    f"{row['name']} · #{row['id']}": row["id"]
                    for row in data.get("items", [])
                    if row.get("owner_id") == self.user["id"]
                }
                class_field = (
                    "class_id",
                    "Class (required for RESTRICTED)",
                    ("",) + tuple(choices),
                    "",
                    False,
                )

                def normalize(values):
                    if "class_id" in values:
                        values["class_id"] = choices[values["class_id"]]
                    return values

                self._with_topic_form(
                    "Create room",
                    fields + [class_field],
                    "ROOM_CREATE",
                    created,
                    transform=normalize,
                    note="Select your class by name and PUBLIC so its active students can find and join the room. PRIVATE requires a code; RESTRICTED requires the shared room ID. Only approved questions are used.",
                )

            self.send("CLASS_LIST", success=classes_loaded)
        else:
            fields = [
                (key, label, ("PUBLIC", "PRIVATE") if key == "privacy" else kind, default, required)
                for key, label, kind, default, required in fields
            ]
            self._with_topic_form("Create room", fields, "ROOM_CREATE", created)

    @actor_action("ROOM_JOIN")
    def join_room(self, manual=False):
        row = None if manual else self._selected(self.rooms_view)
        if not manual and row is None:
            return

        def joined(data):
            assessment_id = data.get("assessment_id") or (self._id(row) if row else None)
            self._refresh("ROOM_LIST", self.rooms_view)
            if assessment_id is not None:
                self.room_detail(assessment_id)
            self.status.set(
                "Joined. Keep Room status open; your paper will open when the organizer starts."
            )

        if row and row.get("privacy") != "PRIVATE":
            self.send("ROOM_JOIN", {"assessment_id": self._id(row)}, joined)
            return
        fields = [("access_code", "Access code (private room)", "str", "", False)]
        fixed = {"assessment_id": self._id(row)} if row else None
        if row is None:
            fields.insert(0, ("assessment_id", "Room assessment ID", "int", "", True))
        return self.show_form(
            "Join room",
            fields,
            "ROOM_JOIN",
            joined,
            fixed=fixed,
            note=row.get("title", "") if row else "Enter the ID shared by the room organizer.",
        )

    def room_action(self, command):
        if command not in ("ROOM_START", "ROOM_END") or not self._can(command):
            return
        row = self._selected(self.rooms_view)
        if not row:
            return
        if self.user["role"] == "STUDENT" and row.get("owner_id") != self.user["id"]:
            self.status.set("Select your own personal room to start or end it.")
            return
        if command == "ROOM_END" and not messagebox.askyesno(
            "End room", "End this room and finalize active participant attempts?", parent=self.root
        ):
            return
        self.send(
            command,
            {"assessment_id": self._id(row)},
            lambda _: self._refresh("ROOM_LIST", self.rooms_view),
        )

    @actor_action("ROOM_DETAIL")
    def room_detail(self, assessment_id=None, show=True):
        row = None if assessment_id is not None else self._selected(self.rooms_view)
        if assessment_id is None and row is None:
            return
        assessment_id = assessment_id if assessment_id is not None else self._id(row)

        def loaded(data):
            if not self.user or (
                not show
                and (
                    assessment_id not in self.room_windows
                    or not self.room_windows[assessment_id].winfo_exists()
                )
            ):
                return
            room = data.get("room") or {}
            window = self.room_windows.get(assessment_id)
            if window is None or not window.winfo_exists():
                window, view, tools = self.show_rows(
                    "Room status — " + room.get("title", str(assessment_id)),
                    [],
                    ("user_id", "username", "joined_at"),
                    return_widgets=True,
                )
                window.room_view, window.room_tools = view, tools
                window.room_summary = tk.StringVar(self.root)
                ttk.Label(view.master, textvariable=window.room_summary, padding=5, wraplength=760).pack(
                    fill="x", before=view
                )
                self.room_windows[assessment_id] = window
            if show:
                window.deiconify()
                window.lift()
            # Poll và event có thể mang cùng dữ liệu. Không dựng lại nút nếu người dùng đang bấm.
            if getattr(window, "room_data", None) == data:
                return
            window.room_data = data
            window.room_view.set_rows(data.get("members", []))
            members = data.get("members", [])
            joined = any(member.get("user_id") == self.user["id"] for member in members)
            own_attempt = data.get("own_attempt_id")
            hint = (
                "Wait for students to join, then Start room."
                if room.get("owner_id") == self.user["id"]
                else (
                    "You have joined. Wait here; your paper opens when the organizer starts."
                    if joined and not own_attempt
                    else "Select Join selected in Rooms before the test starts."
                )
            )
            if own_attempt:
                hint = "Your attempt is ready. Open my attempt to answer, or Review my result after submission."
            if room.get("status") == "ONGOING" and not own_attempt:
                hint = "Test in progress. End room closes all active attempts."
            if room.get("status") == "FINISHED":
                hint = "Room finished. Scores are now released by the server."
            if room.get("status") == "WAITING" and room.get("owner_id") == self.user["id"]:
                if self.user["role"] == "STUDENT" and not joined:
                    hint = "Join this room first if you also want to take the test."
                if room.get("privacy") == "PRIVATE":
                    hint += "  Access code: " + str(room.get("access_code", ""))
            if room.get("status") == "WAITING" and members and room.get("owner_id") == self.user["id"]:
                hint = hint.replace(
                    "Wait for students to join, then Start room.",
                    "Check the roster, then click Start room.",
                )
            window.room_summary.set(
                f"Room #{assessment_id} | Status: {room.get('status')} | Participants: {len(members)} | Deadline: {display_time(room.get('deadline_at'))}\n{hint}"
            )
            tools = window.room_tools
            for child in tools.winfo_children():
                child.destroy()
            self._button(tools, "Close", window.destroy)
            self._button(tools, "Refresh status", lambda: self.room_detail(assessment_id))
            if self.user["role"] == "STUDENT" and not joined and room.get("status") == "WAITING":
                self._button(
                    tools,
                    "Join this room",
                    lambda: self.send(
                        "ROOM_JOIN",
                        {"assessment_id": assessment_id, "access_code": room.get("access_code") or ""},
                        lambda _: self.room_detail(assessment_id),
                    ),
                )
            if self.user["role"] == "STUDENT" and own_attempt:
                self._button(tools, "Open my attempt", lambda: self.open_attempt(own_attempt))
                self._button(tools, "Review my result", lambda: self.review_result(own_attempt))
            plan = data.get("selection") or {}
            if plan.get("mode"):
                window.room_summary.set(
                    window.room_summary.get()
                    + f"\n{plan['mode'].title()} · {room['question_count']} questions"
                )

                def inspect():
                    def loaded(stats):
                        names = {row["topic_id"]: row["name"] for row in stats["items"]}
                        rows = [
                            dict(row, topic=names.get(row["topic_id"], str(row["topic_id"])))
                            for row in plan.get("blueprint", [])
                        ]
                        if rows:
                            self.show_rows(
                                "Confirmed blueprint", rows, ("topic", "easy", "medium", "hard")
                            )
                        else:
                            self.show_details(
                                "Random question pool",
                                dict(
                                    questions=plan["question_count"],
                                    topics=", ".join(names.get(t, str(t)) for t in plan["topic_ids"]),
                                    levels=", ".join(plan["difficulties"]),
                                ),
                            )

                    self.send("QUESTION_POOL_STATS", {}, loaded)

                self._button(tools, "View blueprint", inspect)
            if room.get("owner_id") == self.user["id"]:
                if room.get("status") == "WAITING":

                    def edit():
                        def update(selection):
                            def saved(_):
                                self._refresh("ROOM_LIST", self.rooms_view)
                                if window.winfo_exists():
                                    window.room_data = {}
                                    self.room_detail(assessment_id)

                            self.send(
                                "ROOM_UPDATE_BLUEPRINT",
                                {"assessment_id": assessment_id, "selection": selection},
                                saved,
                                lambda e: window.winfo_exists() and window.room_summary.set(e),
                            )

                        self.open_blueprint(window, plan if plan.get("mode") else None, update)

                    self._button(tools, "Edit blueprint", edit)
                    start = self._button(
                        tools,
                        "Start room",
                        lambda: self.send(
                            "ROOM_START",
                            {"assessment_id": assessment_id},
                            lambda _: self.room_detail(assessment_id),
                            lambda e: window.winfo_exists() and window.room_summary.set(e),
                        ),
                    )
                    if not members:
                        start.configure(state="disabled")
                self._button(
                    tools,
                    "Owner results",
                    lambda: self.send(
                        "ROOM_RESULTS",
                        {"assessment_id": assessment_id},
                        lambda result: self.show_result_rows("Room owner results", result),
                    ),
                )
            if (
                self.user["role"] == "STUDENT"
                and own_attempt
                and room.get("status") == "ONGOING"
                and own_attempt not in self._opened_room_attempts
            ):
                current = self.current_attempt
                if not current or current.get("status") != "ACTIVE" or current.get("id") == own_attempt:
                    self._opened_room_attempts.add(own_attempt)
                    window.withdraw()
                    self.open_attempt(own_attempt)
                    self.root.lift()

        def failed(reason):
            window = self.room_windows.get(assessment_id)
            if window and window.winfo_exists() and reason.startswith(("FORBIDDEN", "NOT_FOUND")):
                window.destroy()
                self.room_windows.pop(assessment_id, None)
                self._refresh("ROOM_LIST", self.rooms_view)

        self.send("ROOM_DETAIL", {"assessment_id": assessment_id}, loaded, failed)
