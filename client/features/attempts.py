import json
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from client.shared.widgets import LETTERS, actor_action, scrollable_body


class AttemptViews:
    def _attempt_tab(self):
        tab, tools = self._tab(
            "Current attempt", "Select an option to save it. Wait for confirmation before leaving."
        )
        self.attempt_tab = tab
        self.attempt_label = tk.StringVar(
            self.root,
            value="No attempt open. Start practice, a room or homework; or resume from History.",
        )
        self.deadline_label, self.answer_status = tk.StringVar(self.root), tk.StringVar(self.root)
        for label, action in [
            ("Reload from server", self.reload_attempt),
            ("Submit attempt", self.submit_attempt),
            (
                "Review server result",
                lambda: self.review_result(self.current_attempt["id"]) if self.current_attempt else None,
            ),
            ("Abandon untimed practice", self.abandon_attempt),
        ]:
            button = self._button(tools, label, action)
            if label == "Abandon untimed practice":
                self.abandon_button = button
            elif label == "Submit attempt":
                self.submit_button = button
        ttk.Label(tab, textvariable=self.attempt_label, style="Title.TLabel", wraplength=850).pack(
            anchor="w"
        )
        ttk.Label(tab, textvariable=self.deadline_label, foreground="#9a3e13").pack(anchor="w")
        navigation = ttk.Frame(tab)
        navigation.pack(side="bottom", fill="x", pady=3)
        ttk.Label(tab, textvariable=self.answer_status, wraplength=850).pack(side="bottom", anchor="w")
        paper = scrollable_body(tab)
        self.question_text = ttk.Label(
            paper, wraplength=800, font=("Segoe UI", 12), padding=6, background="#f4f7fa"
        )
        self.question_text.canvas = paper.master
        self.question_text.pack(fill="x", pady=4)
        self.answer_choice = tk.StringVar(self.root, value="")
        self.answer_radios = []
        for letter in LETTERS:
            radio = tk.Radiobutton(
                paper,
                text=letter,
                variable=self.answer_choice,
                value=letter,
                command=self.answer_changed,
                anchor="w",
                justify="left",
                wraplength=1000,
                font=("Segoe UI", 10),
                background="#dcdad5",
            )
            radio.pack(anchor="w", fill="x", pady=2)
            self.answer_radios.append(radio)

        def wrap_paper(event):
            for child in paper.winfo_children():
                child.configure(wraplength=max(1, event.width - 60))

        paper.bind("<Configure>", wrap_paper, add="+")
        for label, action in [
            ("← Previous", lambda: self.navigate_question(-1)),
            ("Next →", lambda: self.navigate_question(1)),
            ("Save selected answer", self.save_answer),
            ("Clear answer", self.clear_answer),
        ]:
            self._button(navigation, label, action)
        self._render_question()

    @actor_action("ATTEMPT_GET")
    def open_attempt(self, attempt_id):
        def loaded(data):
            attempt = data.get("attempt") or {}
            if "id" not in attempt:
                self.status.set("Server attempt response is missing its ID.")
                return
            self.current_attempt, self.attempt_items = attempt, data.get("items", [])
            self.local_answers = {
                int(row["question_id"]): row.get("choice") for row in data.get("answers", [])
            }
            self.confirmed_answers = self.local_answers.copy()
            self.answer_revisions = {}
            self.question_index = 0
            self.attempt_refreshing = False
            self.notebook.select(self.attempt_tab)
            self._render_question()
            self.status.set("Attempt loaded from the server. Select an answer to save it automatically.")

        self.send("ATTEMPT_GET", {"attempt_id": attempt_id}, loaded)

    @actor_action("ATTEMPT_GET")
    def reload_attempt(self):
        if not self.current_attempt:
            self.status.set("Open an attempt first.")
            return
        if self.local_answers != self.confirmed_answers and not messagebox.askyesno(
            "Reload attempt",
            "Discard unconfirmed local selections and load the saved server answers?",
            parent=self.root,
        ):
            return
        self.open_attempt(self.current_attempt["id"])

    def _render_question(self):
        if not getattr(self, "question_text", None) or not self.question_text.winfo_exists():
            return
        attempt = self.current_attempt
        active = attempt is not None and attempt.get("status") == "ACTIVE" and not self.connection_lost
        self.submit_button.configure(state="normal" if active else "disabled")
        self.abandon_button.configure(
            state="normal"
            if active and attempt.get("mode") == "PRACTICE" and attempt.get("deadline_at") is None
            else "disabled"
        )
        if attempt:
            self.attempt_label.set(
                f"{attempt.get('title', 'Assessment')} | Attempt #{attempt['id']} | {attempt.get('status', '')} | Question {self.question_index + 1 if self.attempt_items else 0}/{len(self.attempt_items)}"
            )
        item = self.attempt_items[self.question_index] if self.attempt_items else None
        if item:
            choices = item.get("choices") or {}
            if isinstance(choices, str):
                choices = json.loads(choices)
            self.answer_choice.set(self.local_answers.get(item["question_id"]) or "")
            for index, letter in enumerate(LETTERS):
                self.answer_radios[index].configure(
                    text=f"{letter}. {choices.get(letter, '')}", state="normal" if active else "disabled"
                )
            question_id = item["question_id"]
            if question_id in self.confirmed_answers and self.local_answers.get(
                question_id
            ) == self.confirmed_answers.get(question_id):
                self.answer_status.set(
                    "Server-confirmed answer: " + str(self.confirmed_answers.get(question_id) or "blank")
                )
            else:
                self.answer_status.set(
                    "No confirmed answer yet."
                    if not self.local_answers.get(question_id)
                    else "Autosave has not confirmed this selection. Reload after reconnect before retrying."
                )
        else:
            for radio in self.answer_radios:
                radio.configure(state="disabled")
        self.question_text.configure(text=item.get("prompt", "") if item else "")
        self.question_text.canvas.yview_moveto(0)

    @actor_action("ANSWER_SET")
    def answer_changed(self):
        if self.connection_lost:
            self._render_question()
            self.answer_status.set(
                "Disconnected. Reconnect and reload the saved answers before making changes."
            )
            return
        if (
            not self.current_attempt
            or not self.attempt_items
            or self.current_attempt.get("status") != "ACTIVE"
        ):
            return
        question_id = self.attempt_items[self.question_index]["question_id"]
        self.local_answers[question_id] = self.answer_choice.get() or None
        self.answer_revisions[question_id] = self.answer_revisions.get(question_id, 0) + 1
        self.answer_status.set("Autosave pending — not yet confirmed by the server.")
        self.save_answer()

    @actor_action("ATTEMPT_GET")
    def navigate_question(self, step):
        if self.attempt_items:
            self.question_index = max(0, min(len(self.attempt_items) - 1, self.question_index + step))
            self._render_question()

    @actor_action("ANSWER_SET")
    def save_answer(self):
        if (
            not self.current_attempt
            or not self.attempt_items
            or self.current_attempt.get("status") != "ACTIVE"
        ):
            self.status.set("Open an active attempt to save answers.")
            return
        attempt_id = self.current_attempt["id"]
        question_id = self.attempt_items[self.question_index]["question_id"]
        choice, revision = self.local_answers.get(question_id), self.answer_revisions.get(question_id, 0)

        # ACK cho A có thể về sau khi người dùng đã chọn B. Chỉ xác nhận đúng phiên bản.
        def saved(_):
            if not self.current_attempt or self.current_attempt["id"] != attempt_id:
                return
            self.confirmed_answers[question_id] = choice
            if self.attempt_items[self.question_index]["question_id"] == question_id:
                self.answer_status.set(
                    "Saved — server confirmed answer " + str(choice or "blank") + "."
                    if self.answer_revisions.get(question_id, 0) == revision
                    else "Earlier selection saved; your latest selection still needs saving."
                )

        def failed(reason):
            if self.current_attempt and self.current_attempt["id"] == attempt_id:
                self.answer_status.set("Save not confirmed: " + reason)

        self.send(
            "ANSWER_SET",
            {"attempt_id": attempt_id, "question_id": question_id, "choice": choice},
            saved,
            failed,
        )

    @actor_action("ANSWER_SET")
    def clear_answer(self):
        if (
            self.current_attempt
            and self.current_attempt.get("status") == "ACTIVE"
            and self.attempt_items
        ):
            self.answer_choice.set("")
            self.answer_changed()

    @actor_action("ATTEMPT_SUBMIT")
    def submit_attempt(self):
        if not self.current_attempt or self.current_attempt.get("status") != "ACTIVE":
            self.status.set("Open an active attempt before submitting.")
            return
        answered = sum(bool(self.local_answers.get(item["question_id"])) for item in self.attempt_items)
        if not messagebox.askyesno(
            "Submit attempt",
            f"Submit {answered}/{len(self.attempt_items)} answered questions?\nThe server will finalize this attempt.",
            parent=self.root,
        ):
            return
        attempt_id = self.current_attempt["id"]
        answers = {
            str(item["question_id"]): self.local_answers.get(item["question_id"])
            for item in self.attempt_items
        }

        def submitted(data):
            if self.current_attempt and self.current_attempt["id"] == attempt_id:
                self.current_attempt = data.get("attempt") or self.current_attempt
                self._render_question()
            self._refresh("HISTORY", self.history_view)
            self.review_result(attempt_id)

        self.send(
            "ATTEMPT_SUBMIT",
            {"attempt_id": attempt_id, "answers": answers},
            submitted,
            lambda reason: self.answer_status.set("Submission not confirmed: " + reason),
        )

    @actor_action("PRACTICE_ABANDON")
    def abandon_attempt(self):
        attempt = self.current_attempt
        if (
            not attempt
            or attempt.get("mode") != "PRACTICE"
            or attempt.get("deadline_at") is not None
            or attempt.get("status") != "ACTIVE"
        ):
            self.status.set("Only active untimed practice can be abandoned.")
            return
        if messagebox.askyesno(
            "Abandon practice", "Abandon this untimed practice without a score?", parent=self.root
        ):

            def done(data):
                self.current_attempt = data.get("attempt") or self.current_attempt
                self._render_question()
                self._refresh("HISTORY", self.history_view)

            self.send("PRACTICE_ABANDON", {"attempt_id": attempt["id"]}, done)

    @actor_action("ATTEMPT_RESULT")
    def review_result(self, attempt_id, background=False):
        def loaded(data):
            attempt = data.get("attempt") or {}
            window = self.result_windows.get(attempt_id)
            if window and window.winfo_exists() and getattr(window, "result_data", None) == data:
                if not background:
                    window.deiconify()
                    window.lift()
                return
            if background and (not window or not window.winfo_exists()):
                return
            if window is None or not window.winfo_exists():
                window = tk.Toplevel(self.root)
                self.result_windows[attempt_id] = window
            for child in window.winfo_children():
                child.destroy()
            window.result_data = data
            window.assessment_id = attempt.get("assessment_id")
            window.score_visible = data.get("score_visible", False)
            window.watch_result = not data.get("feedback_visible") and attempt.get("status") not in (
                "ABANDONED",
                "VOID",
            )
            window.title("Server result — attempt " + str(attempt_id))
            window.geometry(
                f"{min(920, self.root.winfo_screenwidth() - 40)}x{min(680, self.root.winfo_screenheight() - 100)}"
            )
            body = ttk.Frame(window, padding=16)
            body.pack(fill="both", expand=True)
            ttk.Label(
                body,
                text=attempt.get("title", "Assessment result"),
                wraplength=800,
                style="Header.TLabel",
            ).pack(anchor="w")
            score_visible, feedback = (
                data.get("score_visible", False),
                data.get("feedback_visible", False),
            )
            summary = f"Status: {attempt.get('status', 'unknown')} | Reason: {attempt.get('end_reason') or '—'}"
            summary += (
                f"\nServer score: {attempt.get('score', '—')} | Correct: {attempt.get('correct_count', '—')} / {attempt.get('valid_count', '—')}"
                if score_visible
                else "\nTotal score is not released. The server has withheld it."
            )
            if attempt.get("status") == "ABANDONED":
                summary = "Untimed practice abandoned. No score or answer key."
            elif attempt.get("status") == "ACTIVE":
                summary = "Attempt in progress. Return to Current attempt to finish."
            elif not score_visible and attempt.get("mode") == "ROOM":
                summary += "\nWait for the room to finish. This window updates automatically."
            else:
                summary += (
                    "\nQuestion feedback is available."
                    if feedback
                    else "\nQuestion feedback opens after the due time and score release."
                )
            ttk.Label(body, text=summary, wraplength=850).pack(anchor="w", pady=12)
            actions = ttk.Frame(body)
            actions.pack(side="bottom", fill="x", pady=(8, 0))
            text = scrolledtext.ScrolledText(body, wrap="word", font=("Segoe UI", 11))
            text.pack(fill="both", expand=True)
            answers = {row["question_id"]: row.get("choice") for row in data.get("answers", [])}
            items = data.get("items") or []
            if feedback and items:
                blank = sum(not answers.get(row["question_id"]) for row in items)
                wrong = len(items) - blank - attempt["correct_count"]
                elapsed = attempt["finalized_at"] - attempt["started_at"]
                text.insert("end", f"Incorrect: {wrong}    Blank: {blank}    Elapsed: {elapsed} s\n")
                for field in ("difficulty", "topic_id"):
                    buckets = {}
                    for row in items:
                        bucket = buckets.setdefault(row[field], [0, 0])
                        bucket[0] += answers.get(row["question_id"]) == row["correct_choice"]
                        bucket[1] += 1
                    text.insert(
                        "end",
                        ("Difficulty" if field == "difficulty" else "Topic ID")
                        + ": "
                        + "    ".join(f"{key} ({n}/{total})" for key, (n, total) in buckets.items())
                        + "\n",
                    )
                text.insert("end", "\n")
            if not items:
                for question_id, choice in answers.items():
                    text.insert("end", f"Question #{question_id}: {choice or 'Blank'}\n")
            for index, item in enumerate(items, 1):
                text.insert("end", f"{index}. {item.get('prompt', '')}\n")
                choices = item.get("choices") or {}
                if isinstance(choices, str):
                    choices = json.loads(choices)
                for letter in LETTERS:
                    text.insert("end", f"   {letter}. {choices.get(letter, '')}\n")
                text.insert(
                    "end", "Your answer: " + str(answers.get(item["question_id"]) or "Blank") + "\n"
                )
                if feedback:
                    text.insert(
                        "end",
                        "Correct answer: "
                        + str(item.get("correct_choice", "—"))
                        + "\nExplanation: "
                        + str(item.get("explanation") or "")
                        + "\n",
                    )
                text.insert("end", "\n")
            text.configure(state="disabled")
            ttk.Button(
                actions, text="Refresh result", command=lambda: self.review_result(attempt_id)
            ).pack(side="left")
            ttk.Button(actions, text="Close", command=window.destroy).pack(side="right")

        self.send("ATTEMPT_RESULT", {"attempt_id": attempt_id}, loaded)
