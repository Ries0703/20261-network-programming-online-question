from tkinter import ttk

from client.shared.widgets import DIFFICULTIES, LETTERS, RecordsView, actor_action


class QuestionViews:
    def _topics_tab(self):
        tab, tools = self._tab(
            "Topics",
            "Create an approved topic before a Teacher contributes questions. Questions still require separate Admin approval.",
        )
        self.topics_view = RecordsView(tab, ("id", "name", "status"))
        self.topics_view.pack(fill="both", expand=True)
        self._button(tools, "Refresh topics", lambda: self._refresh("TOPICS_LIST", self.topics_view))
        self._button(tools, "Create topic", self.create_topic)
        self._button(
            tools,
            "Question pool",
            lambda: self.send(
                "QUESTION_POOL_STATS",
                {},
                lambda r: self.show_rows(
                    "Approved question counts", r["items"], ("name", "easy", "medium", "hard", "total")
                ),
            ),
        )
        self._refresh("TOPICS_LIST", self.topics_view)

    @actor_action("TOPIC_CREATE")
    def create_topic(self):
        return self.show_form(
            "Create topic",
            [("name", "Topic name", "str", "", True)],
            "TOPIC_CREATE",
            lambda _: self._refresh("TOPICS_LIST", self.topics_view),
            note="Use a distinct name for this assessment so its questions can be selected together.",
        )

    @actor_action("TOPICS_LIST")
    def show_topics(self):
        self.send(
            "TOPICS_LIST",
            success=lambda data: self.show_rows(
                "Available topics", data.get("items", []), ("id", "name", "status")
            ),
        )

    def _question_tab(self):
        description = (
            "Your question contributions and their server review status."
            if self.user["role"] == "TEACHER"
            else "Review pending submissions and create questions. Only approved questions are used in assessments."
        )
        tab, tools = self._tab("Questions", description)
        self.questions_view = RecordsView(
            tab, ("id", "status", "topic_id", "difficulty", "prompt", "creator_id", "review_comment")
        )
        self.question_filters(tab)
        self.questions_view.pack(fill="both", expand=True)
        self._button(
            tools, "Refresh questions", lambda: self._refresh("QUESTION_LIST", self.questions_view)
        )
        self._button(tools, "View topics", self.show_topics)
        self._button(tools, "View selected", self.view_question)
        self._button(tools, "Create question", self.create_question)
        if self.user["role"] == "ADMIN":
            self._button(
                tools,
                "Pending only",
                lambda: self._refresh("QUESTION_LIST", self.questions_view, {"status": "PENDING"}),
            )
            self._button(tools, "Review selected", self.review_question)
            self._button(tools, "Deactivate", self.deactivate_question)
        self._refresh(
            "QUESTION_LIST",
            self.questions_view,
            {"status": "PENDING"} if self.user["role"] == "ADMIN" else {},
        )

    @actor_action("QUESTION_CREATE")
    def create_question(self):
        fields = [
            ("difficulty", "Difficulty", DIFFICULTIES[1:], "EASY", True),
            ("prompt", "Question text", "text", "", True),
        ]
        fields += [(letter, "Answer " + letter, "str", "", True) for letter in LETTERS]
        fields += [
            ("correct_choice", "Correct answer", LETTERS, "A", True),
            ("explanation", "Explanation", "text", "", False),
        ]

        def normalize(values):
            values["choices"] = {letter: values.pop(letter) for letter in LETTERS}
            return values

        self._with_topic_form(
            "Submit question for approval",
            fields,
            "QUESTION_CREATE",
            lambda _: self._refresh("QUESTION_LIST", self.questions_view),
            required=True,
            transform=normalize,
        )

    @actor_action("QUESTION_LIST")
    def view_question(self):
        row = self._selected(self.questions_view)
        if row:
            self.show_details("Question " + str(row["id"]), row)

    @actor_action("QUESTION_REVIEW")
    def review_question(self):
        row = self._selected(self.questions_view)
        if row:
            self.show_form(
                "Review question " + str(row["id"]),
                [
                    (
                        "decision",
                        "Review decision",
                        ("APPROVED", "REJECTED", "REVISION_REQUIRED"),
                        "APPROVED",
                        True,
                    ),
                    ("comment", "Review comment", "text", "", False),
                ],
                "QUESTION_REVIEW",
                lambda _: self._refresh("QUESTION_LIST", self.questions_view, {"status": "PENDING"}),
                fixed={"question_id": row["id"]},
                note=row.get("prompt", ""),
            )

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
