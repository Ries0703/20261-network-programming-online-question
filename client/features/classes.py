from tkinter import messagebox

from client.shared.widgets import RecordsView, actor_action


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

    def leave_class(self):
        if not self._can("CLASS_LEAVE"):
            return
        row = self._selected(self.classes_view)
        if not row:
            return
        if row.get("member_status") != "ACTIVE":
            self.status.set("Select a class you have joined.")
            return
        if messagebox.askyesno(
            "Leave class",
            f"Leave {row['name']}? Assigned homework and ongoing exams remain.",
            parent=self.root,
        ):
            self.send(
                "CLASS_LEAVE",
                {"class_id": row["id"]},
                lambda _: self._refresh("CLASS_LIST", self.classes_view),
            )

    def membership_buttons(self, window, view, row, tools):
        def change(command, expected, action):
            if not self._can(command):
                return
            member = self._selected(view)
            if not member:
                return
            if member["status"] != expected:
                self.status.set(f"Select a membership with status {expected}.")
                return
            prompt = f"{action} for {member['username']} in {row['name']}?"
            if expected == "ACTIVE":
                prompt += " Assigned homework and ongoing exams remain."
            if messagebox.askyesno(action, prompt, parent=window):
                self.send(
                    command,
                    {"class_id": row["id"], "user_id": member["user_id"]},
                    lambda _: (
                        self._refresh("CLASS_MEMBERS", view, {"class_id": row["id"]})
                        if window.winfo_exists()
                        else None
                    ),
                )

        self._button(
            tools, "Reject request", lambda: change("CLASS_REJECT", "PENDING", "Reject request")
        )
        self._button(tools, "Remove member", lambda: change("CLASS_REMOVE", "ACTIVE", "End membership"))
