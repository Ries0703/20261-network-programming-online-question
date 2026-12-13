import json
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from client.shared.widgets import RecordsView, display_value, parse_field, scrollable_body


class DialogViews:
    def _with_topic_form(self, title, fields, command, success, required=False, transform=None, note=""):
        # Soạn câu hỏi cần đúng một chủ đề. Tạo bài thi thì chọn nhiều chủ đề ở bước hai.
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

    def show_form(
        self,
        title,
        fields,
        command,
        success,
        fixed=None,
        note="",
        transform=None,
        confirm=None,
        blueprint=False,
    ):
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry(
            f"790x{min(730, window.winfo_screenheight() - 90)}" if len(fields) > 6 else "720x520"
        )
        window.minsize(620, 430)
        outer = ttk.Frame(window, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer, text=("Step 1 of 2 — " if blueprint else "") + title, style="Title.TLabel"
        ).pack(anchor="w", pady=(0, 8))
        actions = ttk.Frame(outer)
        actions.pack(side="bottom", fill="x")
        error = tk.StringVar(window, value="* Required. Server validation and permission rules apply.")
        message = ttk.Label(outer, textvariable=error, foreground="#a33a22", wraplength=560)
        message.pack(side="bottom", fill="x", pady=8)
        message.bind("<Configure>", lambda event: message.configure(wraplength=max(1, event.width - 8)))
        form = scrollable_body(outer)
        if note:
            hint = ttk.Label(form, text=note, wraplength=540)
            hint.grid(row=0, columnspan=2, sticky="w", pady=(0, 10))
            form.bind(
                "<Configure>", lambda event: hint.configure(wraplength=max(1, event.width - 20)), add="+"
            )
        widgets = {}
        form.columnconfigure(1, weight=1)
        for index, (key, label, kind, default, required) in enumerate(fields, start=1):
            ttk.Label(form, text=label + (" *" if required else ""), wraplength=265).grid(
                row=index, column=0, sticky="nw", padx=(0, 14), pady=7
            )
            if kind == "text":
                widget = tk.Text(form, height=3, wrap="word", width=36, font=("Segoe UI", 10))
                widget.insert("1.0", default)
            elif isinstance(kind, tuple):
                widget = ttk.Combobox(form, values=kind, state="readonly")
                widget.set(default)
            else:
                widget = ttk.Entry(form, show="•" if kind == "password" else "")
                widget.insert(0, default)
            widget.grid(row=index, column=1, sticky="ew", pady=7)
            widgets[key] = widget

        def submit():
            try:
                values = dict(fixed or {})
                for key, label, kind, _, required in fields:
                    widget = widgets[key]
                    raw = widget.get("1.0", "end-1c") if kind == "text" else widget.get()
                    if required and not raw.strip():
                        raise ValueError(label + " is required.")
                    try:
                        value = parse_field(raw, kind)
                    except ValueError:
                        raise ValueError(
                            label
                            + ": enter "
                            + (
                                "YYYY-MM-DD HH:MM or epoch seconds."
                                if kind == "time"
                                else "whole numbers."
                                if kind in ("int", "ids")
                                else "a valid value."
                            )
                        ) from None
                    if value is not None:
                        values[key] = value
                if transform:
                    values = transform(values)
            except (ValueError, KeyError) as exc:
                error.set(str(exc))
                return
            if confirm and not messagebox.askyesno(title, confirm, parent=window):
                error.set("Cancelled. No change was sent to the server.")
                return

            def send_request(selection=None):
                if selection is not None:
                    window.last_plan = selection
                    values["selection"] = selection
                submit_button.configure(state="disabled")
                error.set("Waiting for server confirmation…")
                self.send(command, values, done, failed)

            def done(result):
                if window.winfo_exists():
                    window.destroy()
                success(result)

            def failed(reason):
                if window.winfo_exists():
                    error.set(reason)
                    submit_button.configure(state="normal")

            if blueprint:
                self.open_blueprint(window, getattr(window, "last_plan", None), send_request)
            else:
                send_request()

        submit_button = self._button(actions, "Next →" if blueprint else "Send to server", submit)
        self._button(actions, "Cancel", window.destroy)
        first = next(iter(widgets.values()), None)
        if first is not None:
            first.focus_set()
        window.form_widgets, window.submit_form = widgets, submit
        window.form_error = error

        def release_form(event):
            nonlocal error
            if event.widget is window:
                # Destroy runs on Tk's thread; do not leave a Tk variable in a
                # window → submit closure cycle for a socket thread's GC.
                window.form_error = None
                window.submit_form = None
                window.form_widgets = {}
                error = None

        window.bind("<Destroy>", release_form, add="+")
        return window

    def show_rows(self, title, rows, columns, return_widgets=False):
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry(f"{min(980, window.winfo_screenwidth() - 36)}x580")
        window.minsize(620, 430)
        body = ttk.Frame(window, padding=14)
        body.pack(fill="both", expand=True)
        heading = ttk.Label(body, text=title, style="Title.TLabel", wraplength=560)
        heading.pack(fill="x", pady=(0, 10))
        heading.bind("<Configure>", lambda event: heading.configure(wraplength=max(1, event.width - 8)))
        tools = ttk.Frame(body)
        tools.pack(fill="x", pady=(0, 8))
        view = RecordsView(body, columns)
        view.pack(fill="both", expand=True)
        view.set_rows(rows)
        self._button(tools, "View selected details", lambda: self.show_selected_details(view, title))
        self._button(tools, "Close", window.destroy)
        return (window, view, tools) if return_widgets else window

    def show_result_rows(self, title, data):
        rows = []
        for row in data.get("items", []):
            item = dict(row)
            if isinstance(row.get("representative_grade"), dict):
                item.update(row["representative_grade"])
            if "attempt_id" not in item and "id" in item:
                item["attempt_id"] = item["id"]
            rows.append(item)
        homework = isinstance(data.get("summary"), dict)
        if homework:
            columns = (
                "username",
                "recipient_status",
                "score",
                "ordinal",
                "correct_count",
                "valid_count",
                "attempts_started",
                "answered_all",
                "attempt_id",
                "user_id",
            )
        else:
            columns = (
                "username",
                "status",
                "end_reason",
                "score",
                "correct_count",
                "valid_count",
                "attempt_id",
                "user_id",
            )
        window, view, tools = self.show_rows(title, rows, columns, return_widgets=True)
        if homework:
            view.tree.heading("score", text="Selected grade")
            view.tree.heading("ordinal", text="Selected try")
            policy = data.get("assessment", {}).get("grade_policy", "—")
            summary = " | ".join(
                key.replace("_", " ").title()
                + ": "
                + display_value(key, round(value, 2) if isinstance(value, float) else value)
                for key, value in data["summary"].items()
            )
            ttk.Label(
                tools.master, text=f"Grade policy: {policy}   |   {summary}", wraplength=900, padding=8
            ).pack(before=view, fill="x")
        return window

    def show_selected_details(self, view, title):
        row = self._selected(view)
        if row:
            self.show_details(title, row)

    def show_details(self, title, data):
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry("760x550")
        body = ttk.Frame(window, padding=16)
        body.pack(fill="both", expand=True)
        heading = ttk.Label(body, text=title, style="Title.TLabel", wraplength=710)
        heading.pack(fill="x", pady=(0, 12))
        heading.bind("<Configure>", lambda event: heading.configure(wraplength=max(1, event.width - 8)))
        ttk.Button(body, text="Close", command=window.destroy).pack(
            side="bottom", anchor="e", pady=(10, 0)
        )
        text = scrolledtext.ScrolledText(body, wrap="word", font=("Segoe UI", 11))
        text.pack(fill="both", expand=True)
        for key, value in data.items():
            if key in ("choices", "choices_json") and isinstance(value, str):
                try:
                    value = json.loads(value)
                except ValueError:
                    pass
            rendered = (
                "\n".join(f"  {child}: {child_value}" for child, child_value in value.items())
                if isinstance(value, dict)
                else display_value(key, value)
            )
            text.insert("end", key.replace("_", " ").title() + ":\n" + rendered + "\n\n")
        text.configure(state="disabled")
        return window
