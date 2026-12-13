"""Native Tk desktop application using the C server's direct JSONL TCP API."""

import argparse
import queue

# Support both python client/app.py and python -m client.app.
import sys
import tkinter as tk
from pathlib import Path
from tkinter import scrolledtext, ttk

if __name__ == "__main__" and not __package__ and not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from client.features.admin import AdminViews
from client.features.attempts import AttemptViews
from client.features.blueprint import open_blueprint
from client.features.classes import ClassroomViews
from client.features.homework import HomeworkViews
from client.features.practice import PracticeViews
from client.features.questions import QuestionViews
from client.features.reports import ReportViews
from client.features.rooms import RoomViews
from client.features.session import SessionViews
from client.shared.controller import ClientController
from client.shared.dialogs import DialogViews
from client.shared.network import ClientConnection
from client.shared.widgets import scrollable_body

DEFAULT_HOST = "anhdung0401.id.vn"


# Mỗi nhóm màn hình dùng chung một kết nối, phiên đăng nhập và bài đang mở trong cửa sổ này.
class TestingApp(
    AdminViews,
    QuestionViews,
    ClassroomViews,
    RoomViews,
    ReportViews,
    AttemptViews,
    DialogViews,
    HomeworkViews,
    PracticeViews,
    SessionViews,
    ClientController,
):
    open_blueprint = open_blueprint
    scrollable_body = staticmethod(scrollable_body)

    def __init__(self, root, host=DEFAULT_HOST, port=5051):
        self.root = root
        self.messages = queue.Queue()
        self.connection = ClientConnection(self.messages)
        self.pending = {}
        self.boundary = None
        self.user = self.token = self.current_attempt = None
        self.attempt_items = []
        self.local_answers, self.confirmed_answers, self.answer_revisions = {}, {}, {}
        self.question_index = 0
        self.attempt_refreshing = self.closed = False
        self.room_windows, self.result_windows = {}, {}
        self._opened_room_attempts = set()
        self._workflow_refresh_at = 0
        root.title("Online Testing — Desktop")
        root.geometry(
            f"{min(1180, root.winfo_screenwidth() - 36)}x{min(840, root.winfo_screenheight() - 90)}"
        )
        root.minsize(900, 600)
        style = ttk.Style(root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("TButton", padding=(9, 5))
        style.configure("Header.TLabel", font=("Segoe UI", 19, "bold"))
        style.configure("Title.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("Treeview", rowheight=28)
        self.host, self.port = tk.StringVar(root, value=host), tk.StringVar(root, value=str(port))
        self.status = tk.StringVar(root, value="Connect directly to the testing server, then sign in.")
        self.connection_notice = tk.StringVar(
            root, value="Disconnected — click Connect / reconnect, then sign in."
        )
        self.connection_lost = False
        self.session_endpoint = None
        self.identity = tk.StringVar(root, value="Not signed in")
        self.role_guidance = tk.StringVar(root)
        self._build_shell()
        self._build_auth()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._drain_after_id = root.after(50, self._drain_messages)
        self._tick_after_id = root.after(250, self._tick)

    def _build_shell(self):
        header = ttk.Frame(self.root, padding=(12, 2))
        header.pack(fill="x")
        ttk.Label(header, text="Online Testing", style="Header.TLabel").pack(side="left")
        ttk.Label(header, textvariable=self.identity).pack(side="right", padx=8)
        self.log_toggle = ttk.Button(header, text="Show activity", command=self.toggle_activity)
        self.log_toggle.pack(side="right")
        bar = ttk.Frame(self.root, padding=(12, 0))
        bar.pack(fill="x")
        ttk.Label(bar, text="Server host").pack(side="left")
        ttk.Entry(bar, textvariable=self.host, width=16).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Label(bar, text="TCP port").pack(side="left")
        ttk.Entry(bar, textvariable=self.port, width=8).pack(side="left", padx=6)
        self.connect_button = ttk.Button(bar, text="Connect / reconnect", command=self.connect)
        self.connect_button.pack(side="left", padx=6)
        ttk.Button(bar, text="Sign out", command=self.logout).pack(side="right")
        self.password_button = ttk.Button(
            bar, text="Change password", command=self.change_password, state="disabled"
        )
        self.password_button.pack(side="right", padx=6)
        self.connection_notice_label = ttk.Label(
            self.root,
            textvariable=self.connection_notice,
            foreground="#a32620",
            font=("Segoe UI", 11, "bold"),
        )
        for label in (
            self.connection_notice_label,
            ttk.Label(self.root, textvariable=self.status, foreground="#164d72"),
            ttk.Label(self.root, textvariable=self.role_guidance, font=("Segoe UI", 10, "bold")),
        ):
            label.configure(wraplength=860, padding=(12, 1))
            label.pack(fill="x")
            label.bind(
                "<Configure>", lambda event: event.widget.configure(wraplength=max(1, event.width - 30))
            )
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=4)
        logframe = ttk.LabelFrame(self.root, text="Server activity / connection status", padding=2)
        self.logframe = logframe
        self.log = scrolledtext.ScrolledText(
            logframe, height=4, wrap="word", state="disabled", font=("Consolas", 9)
        )
        self.log.pack(fill="x")

    def toggle_activity(self):
        if self.logframe.winfo_manager():
            self.logframe.pack_forget()
            self.log_toggle.configure(text="Show activity")
        else:
            self.logframe.pack(fill="x", side="bottom", before=self.notebook, padx=12, pady=(0, 4))
            self.log_toggle.configure(text="Hide activity")

    def _clear_tabs(self):
        for tab in self.notebook.tabs():
            self.notebook.nametowidget(tab).destroy()

    def _tab(self, name, description):
        tab = ttk.Frame(self.notebook, padding=12)
        self.notebook.add(tab, text=name)
        ttk.Label(tab, text=description, wraplength=850).pack(anchor="w", pady=(0, 4))

        def resize_labels(event):
            for child in tab.winfo_children():
                if isinstance(child, ttk.Label) and child.cget("wraplength"):
                    child.configure(wraplength=max(1, event.width - 24))

        tab.bind("<Configure>", resize_labels)
        tools = ttk.Frame(tab)
        tools.pack(fill="x", pady=(0, 4))
        return tab, tools

    def _button(self, tools, label, command):
        button = ttk.Button(tools, text=label, command=command)
        if tools.pack_slaves() or tools.pack_info()["fill"] != "x":
            # Search filters and sign-in actions share their existing packed row.
            button.pack(side="left", padx=(0, 6), pady=2)
            return button

        def wrap_buttons(event=None):
            x = y = height = 0
            available = tools.winfo_width() if tools.winfo_width() > 1 else 840
            for child in tools.winfo_children():
                width = child.winfo_reqwidth()
                if x and x + width > available:
                    x = 0
                    y += height + 4
                    height = 0
                child.place(x=x, y=y)
                x += width + 6
                height = max(height, child.winfo_reqheight())
            tools.configure(height=y + height)

        if not tools.bind("<Configure>"):
            tools.bind("<Configure>", wrap_buttons)
        wrap_buttons()
        return button

    def _selected(self, view):
        row = view.selected()
        if row is None:
            self.status.set("Select a row in the table first.")
        return row

    @staticmethod
    def _id(row):
        return row.get("assessment_id", row.get("id"))

    def _refresh(self, command, view, data=None):
        if not self._can(command):
            return

        def loaded(result):
            if not view.winfo_exists():
                return
            rows = result.get("items", [])
            if command == "QUESTION_LIST" and self.user["role"] == "TEACHER":
                rows = [row for row in rows if row.get("creator_id") == self.user["id"]]
            if command == "QUESTION_LIST":
                rows = self.filtered_questions(rows)
            view.set_rows(rows)

        self.send(command, data, loaded)

    def _build_workspace(self):
        self._clear_tabs()
        if self.boundary is None:
            self._resume_failed("Sign in with a supported actor.")
            return
        self.boundary.build(self)

    def close(self):
        if self.closed:
            return
        self.closed = True
        for attribute in ("_drain_after_id", "_tick_after_id"):
            after_id = getattr(self, attribute, None)
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, attribute, None)
        self.pending.clear()
        self.connection.close()
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Native Tk testing client using direct TCP")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=5051)
    parser.add_argument(
        "--username", default="", help="Prefill the sign-in username; password is entered locally."
    )
    parser.add_argument("--window-title", default="", help="Label this desktop instance before sign-in.")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Build native widgets and exit; no business data is generated.",
    )
    args = parser.parse_args(argv)
    root = tk.Tk()
    app = TestingApp(root, args.host, args.port)
    app.username.set(args.username)
    if args.window_title:
        root.title(args.window_title)
    if not args.smoke:
        root.after(100, app.connect)
    if args.smoke:

        def smoke():
            root.update_idletasks()
            print("Tk desktop ready; direct TCP connection and sign-in controls rendered.", flush=True)
            app.close()

        root.after(200, smoke)
    root.mainloop()


if __name__ == "__main__":
    main()
