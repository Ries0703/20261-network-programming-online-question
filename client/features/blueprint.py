"""Shared question selection for rooms, homework and practice."""

import tkinter as tk
from tkinter import ttk

LEVELS = ("easy", "medium", "hard")
ERROR = "#a32620"


def open_blueprint(app, parent, initial, on_confirm):
    window = BlueprintWindow(app, parent, initial or {}, on_confirm)
    app.send("QUESTION_POOL_STATS", {}, window.load, window.failed)
    return window


def number(raw):
    value = raw.strip()
    if not value.isascii() or not value.isdigit() or len(value) > 9:
        raise ValueError("Use whole numbers of zero or more.")
    return int(value)


class BlueprintWindow(tk.Toplevel):
    def __init__(self, app, parent, initial, on_confirm):
        super().__init__(parent)
        self.app, self.initial, self.on_confirm = app, initial, on_confirm
        self.title("Step 2 of 2 — Question selection")
        self.transient(parent)
        self.geometry(
            f"{min(930, self.winfo_screenwidth() - 48)}x{min(660, self.winfo_screenheight() - 100)}"
        )
        self.minsize(760, 480)
        self.previous_grab = self.grab_current()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _: self.close())
        self.grab_set()
        self.revision = 0
        self.result = None
        self.rows, self.topics, self.cells = {}, {}, {}
        self.entries, self.labels, self.totals = {}, {}, {}
        self.mode = tk.StringVar(self, initial.get("mode", "BALANCED"))
        self.count = tk.StringVar(self, initial.get("question_count", 5))
        self.custom_count = tk.StringVar(self, "0")
        self.percent, self.difficulties = {}, {}
        self.status = tk.StringVar(self, "Loading approved questions…")

        page = ttk.Frame(self, padding=14)
        page.pack(fill="both", expand=True)
        bar = ttk.Frame(page)
        bar.pack(fill="x")
        ttk.Label(bar, text="2 of 2   Choose questions", style="Title.TLabel").pack(
            side="left", padx=(0, 20)
        )
        for mode in ("BALANCED", "RANDOM", "CUSTOM"):
            ttk.Radiobutton(bar, text=mode.title(), variable=self.mode, value=mode).pack(
                side="left", padx=7
            )

        settings = ttk.Frame(page)
        settings.pack(fill="x", pady=10)
        ttk.Label(settings, text="Questions").pack(side="left")
        self.count_entry = ttk.Entry(settings, textvariable=self.count, width=6)
        self.count_entry.pack(side="left", padx=(6, 20))
        self.options = {key: ttk.Frame(settings) for key in ("BALANCED", "RANDOM", "CUSTOM")}
        ttk.Label(
            self.options["CUSTOM"], text="Enter counts by topic. The total is calculated below."
        ).pack()
        for level, default in zip(LEVELS, (40, 40, 20)):
            key = level.upper()
            self.percent[key] = tk.StringVar(
                self, initial.get("difficulty_percent", {}).get(key, default)
            )
            self.difficulties[key] = tk.BooleanVar(
                self, key in initial.get("difficulties", ("EASY", "MEDIUM", "HARD"))
            )
            ttk.Label(self.options["BALANCED"], text=level.title() + " %").pack(side="left")
            ttk.Entry(self.options["BALANCED"], textvariable=self.percent[key], width=5).pack(
                side="left", padx=(4, 12)
            )
            ttk.Checkbutton(
                self.options["RANDOM"], text=level.title(), variable=self.difficulties[key]
            ).pack(side="left", padx=6)

        self.hint = ttk.Label(page)
        self.hint.pack(anchor="w", pady=(0, 6))
        footer = ttk.Frame(page)
        footer.pack(side="bottom", fill="x", pady=(8, 0))
        self.back_button = ttk.Button(footer, text="Back", command=self.close)
        self.back_button.pack(side="left")
        self.confirm_button = ttk.Button(footer, text="Confirm", command=self.confirm, state="disabled")
        self.confirm_button.pack(side="right")
        self.preview_button = ttk.Button(footer, text="Preview", command=self.preview, state="disabled")
        self.preview_button.pack(side="right", padx=8)
        self.message = ttk.Label(page, textvariable=self.status, wraplength=710)
        self.message.pack(side="bottom", fill="x", pady=(5, 0))
        self.summary = ttk.Label(page, style="Title.TLabel")
        self.summary.pack(side="bottom", fill="x")
        self.body = app.scrollable_body(page)
        self.body.columnconfigure(0, weight=1)
        for i, heading in enumerate(("Topic", "Easy", "Medium", "Hard", "Total")):
            ttk.Label(self.body, text=heading, anchor="center" if i else "w").grid(
                row=0, column=i * 2, columnspan=2, sticky="ew", pady=4
            )
        self.mode.trace_add("write", self.show_mode)
        self.show_mode()

    def close(self):
        self.destroy()
        if self.previous_grab and self.previous_grab.winfo_exists():
            self.previous_grab.grab_set()

    def show_mode(self, *_):
        mode = self.mode.get()
        for panel in self.options.values():
            panel.pack_forget()
        self.options[mode].pack(side="left")
        self.count_entry.configure(
            state="disabled" if mode == "CUSTOM" else "normal",
            textvariable=self.custom_count if mode == "CUSTOM" else self.count,
        )
        for entry in self.entries.values():
            if mode == "CUSTOM":
                entry.grid()
            else:
                entry.grid_remove()
        self.hint.configure(
            text={
                "CUSTOM": "Requested / available per topic. Red counts exceed the approved pool.",
                "BALANCED": "Percentages must total 100%. Preview shows requested / available for each topic.",
                "RANDOM": "Random draws from one combined pool. A selected topic may contribute no questions.",
            }[mode]
        )
        if self.rows:
            self.changed()

    def load(self, data):
        if not self.winfo_exists():
            return
        matrix = {row["topic_id"]: row for row in self.initial.get("blueprint", [])}
        selected = self.initial.get(
            "topic_ids", matrix if self.initial.get("mode") == "CUSTOM" else None
        )
        if selected is None:
            selected = [row["topic_id"] for row in data["items"] if row["total"]][:100]
            if not self.initial and self.count.get() == "5":
                self.count.set(max(5, len(selected)))
        for index, row in enumerate(data["items"], 1):
            tid = row["topic_id"]
            self.rows[tid] = row
            self.topics[tid] = tk.BooleanVar(self, tid in selected)
            ttk.Checkbutton(self.body, variable=self.topics[tid]).grid(row=index, column=0, sticky="w")
            name = ttk.Label(self.body, text=row["name"], wraplength=260)
            name.grid(row=index, column=0, sticky="w", padx=(28, 4), pady=5)
            name.bind("<Button-1>", lambda _, var=self.topics[tid]: var.set(not var.get()))
            self.cells[tid] = {}
            for i, level in enumerate(LEVELS, 1):
                var = self.cells[tid][level] = tk.StringVar(self, matrix.get(tid, {}).get(level, 0))
                entry = self.entries[tid, level] = ttk.Entry(self.body, width=5, textvariable=var)
                entry.grid(row=index, column=i * 2, padx=2, pady=3)
                label = self.labels[tid, level] = ttk.Label(self.body, width=10, anchor="center")
                label.grid(row=index, column=i * 2 + 1)
                var.trace_add("write", self.changed)
            self.totals[tid] = ttk.Label(self.body, width=11, anchor="center")
            self.totals[tid].grid(row=index, column=8, columnspan=2)
            self.topics[tid].trace_add("write", self.changed)
        if not self.rows:
            self.failed("No topics available.")
            return
        for var in (self.count, *self.percent.values(), *self.difficulties.values()):
            var.trace_add("write", self.changed)
        self.show_mode()

    def changed(self, *_):
        self.revision += 1
        self.result = None
        self.confirm_button.configure(state="disabled")
        self.preview_button.configure(state="normal")
        self.message.configure(foreground="")
        self.status.set("Preview your selection before confirming.")
        self.render()

    def render(self, shortages=()):
        custom = self.mode.get() == "CUSTOM"
        matrix = {row["topic_id"]: row for row in (self.result or {}).get("blueprint", [])}
        short = {(d["topic_id"], d["difficulty"].lower()) for d in shortages}
        totals = dict.fromkeys(LEVELS, 0)
        invalid = False
        for tid, row in self.rows.items():
            active = self.topics[tid].get()
            subtotal = 0
            for level in LEVELS:
                available = row[level]
                requested = matrix.get(tid, {}).get(level, 0)
                text = f"{requested} / {available}" if matrix else str(available)
                if custom:
                    self.entries[tid, level].configure(state="normal" if active else "disabled")
                    text = f"/ {available}"
                    try:
                        requested = number(self.cells[tid][level].get()) if active else 0
                    except ValueError:
                        requested = 0
                        text, invalid = "Invalid", True
                shortage = (
                    requested > available or (tid, level) in short or (active and (0, level) in short)
                )
                self.labels[tid, level].configure(
                    text=text, foreground=ERROR if shortage or text == "Invalid" else ""
                )
                subtotal += requested
                if active:
                    if matrix or custom:
                        totals[level] += requested
                    elif self.mode.get() != "RANDOM" or self.difficulties[level.upper()].get():
                        totals[level] += available
            text = f"{subtotal} / {row['total']}" if matrix or custom else str(row["total"])
            highlight = (tid, "any") in short or (active and (0, "any") in short)
            self.totals[tid].configure(text=text, foreground=ERROR if highlight else "")
        if custom:
            self.custom_count.set("—" if invalid else sum(totals.values()))
        title = "Requested" if custom or matrix else "Available"
        total = sum(totals.values())

        def label(key, value):
            pct = f" ({100 * value / total:.1f}%)" if (custom or matrix) and total else ""
            return f"{key.title()} {value}{pct}"

        self.summary.configure(
            wraplength=710,
            text="Check highlighted counts."
            if invalid
            else f"{title} {total}    " + "    ".join(label(k, v) for k, v in totals.items()),
        )

    def selection(self):
        mode = self.mode.get()
        ids = [tid for tid, var in self.topics.items() if var.get()]
        if not ids:
            raise ValueError("Select at least one topic.")
        if mode == "CUSTOM":
            rows = []
            for tid in ids:
                counts = {k: number(v.get()) for k, v in self.cells[tid].items()}
                if any(counts.values()):
                    rows.append(dict(topic_id=tid, **counts))
            if not rows:
                raise ValueError("Request at least one question.")
            if sum(row[k] for row in rows for k in LEVELS) > 100:
                raise ValueError("Request at most 100 questions.")
            return dict(mode=mode, blueprint=rows)
        count = number(self.count.get())
        if not 1 <= count <= 100:
            raise ValueError("Request between 1 and 100 questions.")
        result = dict(mode=mode, topic_ids=ids, question_count=count)
        if mode == "BALANCED":
            percent = {k: number(v.get()) for k, v in self.percent.items()}
            if sum(percent.values()) != 100:
                raise ValueError("Difficulty percentages must add up to 100%.")
            if len(ids) > count:
                raise ValueError("Balanced mode requires at least one question per selected topic.")
            result["difficulty_percent"] = percent
        else:
            levels = [k for k, v in self.difficulties.items() if v.get()]
            if not levels:
                raise ValueError("Select at least one difficulty.")
            result["difficulties"] = levels
        return result

    def failed(self, reason):
        if not self.winfo_exists():
            return
        details = getattr(reason, "details", [])
        text = str(reason)
        if self.rows:
            self.preview_button.configure(state="normal")
            self.render(details)
        if details:
            item = details[0]
            name = self.rows.get(item["topic_id"], {}).get("name", "Selected pool")
            text = (
                f"{name} · {item['difficulty']} — requested {item['requested']}, "
                f"available {item['available']}, missing {item['missing']}."
            )
            if len(details) > 1:
                text += f" {len(details)} shortages in total."
        self.status.set(text)
        self.message.configure(foreground=ERROR)

    def preview(self):
        self.changed()
        # Người dùng có thể sửa ma trận trong khi chờ phản hồi của lần Preview trước.
        revision = self.revision
        try:
            selection = self.selection()
        except ValueError as exc:
            self.failed(str(exc))
            return
        self.preview_button.configure(state="disabled")
        self.status.set("Checking availability…")

        def loaded(result):
            if self.winfo_exists() and revision == self.revision:
                self.result = result
                self.render()
                self.status.set(
                    f"Preview approved for {result['question_count']} questions. Confirm to continue."
                )
                self.message.configure(foreground="#176633")
                self.confirm_button.configure(state="normal")

        def failed(reason):
            if revision == self.revision:
                self.failed(reason)

        self.app.send("BLUEPRINT_PREVIEW", selection, loaded, failed)

    def confirm(self):
        if self.result is not None:
            self.close()
            self.on_confirm(self.result)
