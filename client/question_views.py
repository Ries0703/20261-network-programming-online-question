from tkinter import ttk

from client.widgets import DIFFICULTIES, LETTERS, RecordsView, actor_action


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

    def _with_topic_form(self, title, fields, command, success, required=False, transform=None, note=""):
        if not required:
            return self.show_form(
                title, fields, command, success, transform=transform, note=note, blueprint=True
            )

        def loaded(data):
            topics = [row for row in data.get("items", []) if row.get("status") == "APPROVED"]
            if required and not topics:
                self.status.set(
                    "No approved topic is available from the server. A topic must be created before submitting questions."
                )
                return
            choices = {f"{row['id']} · {row['name']}": row["id"] for row in topics}
            labels = tuple(choices) if required else ("",) + tuple(choices)
            topic = (
                "topic_id",
                "Topic" + ("" if required else " (empty = all)"),
                labels,
                next(iter(choices), "") if required else "",
                required,
            )

            def normalized(values):
                if "topic_id" in values:
                    values["topic_id"] = choices[values["topic_id"]]
                return transform(values) if transform else values

            self.show_form(title, [topic] + fields, command, success, transform=normalized, note=note)

        self.send("TOPICS_LIST", success=loaded)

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
