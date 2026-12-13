"""Class membership and question bank controls for the desktop client."""

from tkinter import messagebox, ttk


class ManagementMixin:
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

    def deactivate_question(self):
        if not self._can("QUESTION_DEACTIVATE"):
            return
        row = self._selected(self.questions_view)
        if not row:
            return
        if row["status"] != "APPROVED":
            self.status.set("Select an approved question.")
            return
        return self.show_form(
            f"Deactivate question #{row['id']}",
            [("comment", "Reason", "text", "Deactivated by administrator", True)],
            "QUESTION_DEACTIVATE",
            lambda _: self._refresh("QUESTION_LIST", self.questions_view),
            fixed={"question_id": row["id"]},
            note=row["prompt"],
            confirm="Mark this question as rejected for future attempts? Existing attempts keep their questions.",
        )

    def question_filters(self, tab):
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=4)
        ttk.Label(bar, text="Prompt or topic").pack(side="left")
        self.question_search = ttk.Entry(bar, width=30)
        self.question_search.pack(side="left", padx=6)
        self.question_difficulty = ttk.Combobox(
            bar, state="readonly", width=15, values=("All difficulties", "EASY", "MEDIUM", "HARD")
        )
        self.question_difficulty.current(0)
        self.question_difficulty.pack(side="left", padx=6)

        def search(event=None):
            self._refresh("QUESTION_LIST", self.questions_view)

        def clear():
            self.question_search.delete(0, "end")
            self.question_difficulty.current(0)
            search()

        self.question_search.bind("<Return>", search)
        self._button(bar, "Search all", search)
        self._button(bar, "Clear", clear)

    def filtered_questions(self, rows):
        query = self.question_search.get().strip().casefold()
        difficulty = self.question_difficulty.get()
        return [
            row
            for row in rows
            if (difficulty == "All difficulties" or row.get("difficulty") == difficulty)
            and any(query in row.get(field, "").casefold() for field in ("prompt", "topic_name"))
        ]
