"""Shared form parsing, access checks and reusable Tk widgets."""

import datetime as dt
import json
import tkinter as tk
from functools import wraps
from tkinter import ttk

LETTERS = ("A", "B", "C", "D")
DIFFICULTIES = ("", "EASY", "MEDIUM", "HARD")


def display_time(value):
    if value is None:
        return "No deadline"
    try:
        return dt.datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        return str(value)


def display_value(key, value):
    if value is None:
        return "—"
    if key.endswith("_at"):
        return display_time(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def parse_field(raw, kind):
    if kind == "password":
        return raw if raw else None
    raw = raw.strip()
    if not raw:
        return None
    if kind == "int":
        return int(raw)
    if kind == "ids":
        return [int(value.strip()) for value in raw.split(",")]
    if kind == "time":
        return (
            int(raw) if raw.isdigit() else int(dt.datetime.strptime(raw, "%Y-%m-%d %H:%M").timestamp())
        )
    return raw


def actor_action(command):
    """Check actor authority before touching role-specific widgets."""

    def decorate(method):
        @wraps(method)
        def guarded(self, *args, **kwargs):
            if not self._can(command):
                return None
            return method(self, *args, **kwargs)

        return guarded

    return decorate


def scrollable_body(parent):
    """Keep fixed actions outside a vertically scrolling, width-fitted body."""
    area = ttk.Frame(parent)
    area.pack(fill="both", expand=True)
    canvas = tk.Canvas(area, highlightthickness=0, height=1, width=1, yscrollincrement=16)
    scrollbar = ttk.Scrollbar(area, orient="vertical", command=canvas.yview)
    scrollbar.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    canvas.configure(yscrollcommand=scrollbar.set)
    body = ttk.Frame(canvas, padding=(0, 0, 12, 0))
    item = canvas.create_window((0, 0), window=body, anchor="nw")

    def scroll(event):
        direction = -1 if event.num == 4 or event.delta > 0 else 1
        canvas.yview_scroll(direction * 3, "units")

    def reveal(event):
        widget = event.widget
        top = widget.winfo_y()
        bottom = top + widget.winfo_height()
        if top < canvas.canvasy(0) or bottom > canvas.canvasy(canvas.winfo_height()):
            canvas.yview_moveto(max(0, top - 8) / body.winfo_height())

    def resize(event):
        canvas.configure(scrollregion=(0, 0, event.width, event.height + 16))
        for widget in (body, *body.winfo_children()):
            if not widget.bind("<FocusIn>"):
                widget.bind("<FocusIn>", reveal)
            if not isinstance(widget, (tk.Text, ttk.Combobox)) and not widget.bind("<MouseWheel>"):
                for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                    widget.bind(sequence, scroll)

    body.bind("<Configure>", resize)
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
    return body


class RecordsView(ttk.Frame):
    def __init__(self, master, columns, height=12):
        super().__init__(master)
        self.columns, self.rows = columns, {}
        self.tree = ttk.Treeview(
            self, columns=columns, show="headings", height=height, selectmode="browse"
        )
        for key in columns:
            self.tree.heading(key, text=key.replace("_", " ").title())
            width = 60 if key == "id" else 175 if key.endswith("_at") else 140
            self.tree.column(key, width=width, minwidth=width)
        vertical = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        horizontal = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.empty = ttk.Label(self, text="Refresh to load records from the server.")
        self.empty.grid(row=2, column=0, sticky="w", pady=4)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

    def set_rows(self, rows):
        selected = self.selected()
        selected_id = selected.get("id", selected.get("assessment_id")) if selected else None
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            iid = str(index)
            self.rows[iid] = row
            self.tree.insert(
                "", "end", iid=iid, values=[display_value(key, row.get(key)) for key in self.columns]
            )
            if selected_id is not None and row.get("id", row.get("assessment_id")) == selected_id:
                self.tree.selection_set(iid)
        self.empty.configure(
            text=f"{len(self.rows)} record(s) returned by the server."
            if self.rows
            else "No records available in your server scope."
        )

    def selected(self):
        selected = self.tree.selection()
        return self.rows.get(selected[0]) if selected else None
