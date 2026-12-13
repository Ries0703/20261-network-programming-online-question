"""Native Tk desktop application using the C server's direct JSONL TCP API."""

import argparse
import math
import queue

# Support both python client/app.py and python -m client.app.
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import scrolledtext, ttk

if __name__ == "__main__" and not __package__ and not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from client.admin_views import AdminViews
from client.attempts import AttemptViews
from client.boundaries import PUBLIC, boundary_for
from client.classroom import ClassroomViews
from client.dialogs import DialogViews
from client.management import ManagementMixin
from client.network import ClientConnection
from client.question_views import QuestionViews
from client.reports import ReportViews
from client.rooms import RoomViews
from client.widgets import actor_action, display_time, scrollable_body

DEFAULT_HOST = "127.0.0.1"


class ResponseError(str):
    def __new__(cls, error):
        details = error.get("details") or []
        message = f"{error.get('code', 'ERROR')}: {error.get('message', 'Request rejected.')}"
        if details:
            first = details[0]
            message += f" · Topic {first['topic_id']} / {first['difficulty']}: need {first['requested']}, available {first['available']}."
        obj = super().__new__(cls, message)
        obj.details = details
        return obj


class TestingApp(
    AdminViews,
    QuestionViews,
    ClassroomViews,
    RoomViews,
    ReportViews,
    AttemptViews,
    DialogViews,
    ManagementMixin,
):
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

    def _build_auth(self):
        self._clear_tabs()
        tab = ttk.Frame(self.notebook, padding=6)
        self.notebook.add(tab, text="Sign in")
        ttk.Label(tab, text="Welcome to the testing desktop", style="Header.TLabel").pack(
            anchor="w", pady=(4, 10)
        )
        ttk.Label(
            tab,
            text="On another computer, enter the server LAN IP above and click Connect / reconnect. Registration creates a Student account.",
            wraplength=805,
        ).pack(anchor="w", pady=(0, 8))
        form = ttk.Frame(tab)
        form.pack(anchor="w")
        self.username, self.password = tk.StringVar(self.root), tk.StringVar(self.root)
        for index, (label, variable) in enumerate(
            (("Username", self.username), ("Password", self.password))
        ):
            ttk.Label(form, text=label).grid(row=index, column=0, sticky="w", pady=8)
            entry = ttk.Entry(form, textvariable=variable, width=35, show="•" if index else "")
            entry.grid(row=index, column=1, padx=14, pady=8)
            if index:
                self.password_entry = entry
                entry.bind("<Return>", lambda _: self.login())
            else:
                self.username_entry = entry
        actions = ttk.Frame(tab)
        actions.pack(anchor="w", pady=6)
        self._button(actions, "Sign in", self.login)
        self._button(actions, "Register student account", self.register)
        ttk.Label(
            tab,
            text="After a connection loss, reconnect to resume your session, then reopen your attempt from History.\nReload saved answers before explicitly retrying an unconfirmed operation.",
            wraplength=850,
        ).pack(anchor="w", pady=16)
        self.username_entry.focus_set()

    def _log(self, message):
        self.log.configure(state="normal")
        if int(self.log.index("end-1c").split(".")[0]) > 500:
            self.log.delete("1.0", "101.0")
        self.log.insert("end", time.strftime("%H:%M:%S") + "  " + str(message) + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def connect(self):
        try:
            port = int(self.port.get())
            if not 1 <= port <= 65535 or not self.host.get().strip():
                raise ValueError()
        except ValueError:
            self.status.set("Enter a host and a TCP port between 1 and 65535.")
            return
        self._fail_pending(
            "Connection replaced. Prior operations are unconfirmed; reload before retrying."
        )
        self.connection_lost = True
        self.connection_notice.set("Connecting — wait for server confirmation before continuing.")
        self.connection_notice_label.configure(foreground="#986200")
        self._render_question()
        self.connect_button.configure(state="disabled")
        self.status.set("Connecting…")
        host = self.host.get().strip()
        if self.token and self.session_endpoint != (host, port):
            self._resume_failed("Server changed. Sign in again.")
        self.session_endpoint = (host, port)

        def worker():
            try:
                self.connection.connect(host, port)
                self.messages.put({"type": "CONNECTED"})
            except (OSError, ValueError) as exc:
                self.messages.put({"type": "CONNECT_FAILED", "message": str(exc)})

        threading.Thread(target=worker, daemon=True).start()

    def _can(self, command):
        allowed = command in PUBLIC or bool(
            self.user and self.boundary and self.boundary.permits(command)
        )
        if not allowed:
            self.status.set(
                "This action is unavailable for your signed-in actor. Sign in with the appropriate account."
            )
        return allowed

    def send(self, command, data=None, success=None, failure=None):
        if not self._can(command):
            return None
        try:
            request_id = self.connection.request(command, data or {})
        except (ConnectionError, OSError, ValueError) as exc:
            self.status.set(str(exc))
            self._log(str(exc))
            if failure:
                failure(str(exc))
            return None
        self.pending[request_id] = (command, success, failure, time.monotonic())
        if command not in ("ROOM_DETAIL", "ATTEMPT_RESULT", "ATTEMPT_GET"):
            self.status.set("Waiting for server: " + command.replace("_", " ").lower() + "…")
        return request_id

    def _drain_messages(self):
        self._drain_after_id = None
        if self.closed:
            return
        try:
            for _ in range(200):
                message = self.messages.get_nowait()
                kind = message.get("type")
                if kind == "CONNECTED":
                    self.connect_button.configure(state="normal")
                    self.connection_notice.set("Connected directly to %s:%s" % self.session_endpoint)
                    self.connection_notice_label.configure(foreground="#176633")
                    self.status.set("Connected. Sign in to continue.")
                    self._log(f"Connected directly to {self.host.get()}:{self.port.get()}")
                    if self.token:
                        self.send(
                            "AUTH_RESUME",
                            {"token": self.token},
                            self._authenticated,
                            self._resume_failed,
                        )
                elif kind in ("DISCONNECTED", "CONNECT_FAILED"):
                    self.connect_button.configure(state="normal")
                    self.connection_lost = True
                    self.connection_notice.set(
                        "Disconnected — click Connect / reconnect, sign in if requested, then reload your room or attempt."
                    )
                    self.connection_notice_label.configure(foreground="#a32620")
                    self._render_question()
                    reason = message.get("message", "Connection lost.")
                    self.status.set(
                        reason + " Reconnect, reload and explicitly retry unconfirmed operations."
                    )
                    self._log(reason)
                    self._fail_pending(
                        "Connection lost. This operation is unconfirmed; reconnect and reload before retrying."
                    )
                elif kind == "RESPONSE":
                    pending = self.pending.pop(message.get("request_id"), None)
                    if pending:
                        command, success, failure, _ = pending
                        trace = message.get("trace_id")
                        suffix = f"  [trace #{trace}]" if trace else ""
                        if message.get("ok") is True:
                            if trace and command not in ("ROOM_DETAIL", "ATTEMPT_GET", "ATTEMPT_RESULT"):
                                self._log(command + " OK" + suffix)
                            if command not in ("ROOM_DETAIL", "ATTEMPT_RESULT", "ATTEMPT_GET"):
                                self.status.set(
                                    command.replace("_", " ").capitalize()
                                    + ": confirmed by server."
                                    + suffix
                                )
                            if success:
                                success(message.get("data") or {})
                        else:
                            error = message.get("error") or {}
                            reason = ResponseError(error)
                            self.status.set(reason)
                            self._log(command + " — " + reason + suffix)
                            if error.get("code") == "UNAUTHENTICATED":
                                self._resume_failed(reason)
                            elif failure:
                                failure(reason)
                elif kind == "EVENT":
                    self._event(message)
        except queue.Empty:
            pass
        finally:
            if not self.closed:
                self._drain_after_id = self.root.after(50, self._drain_messages)

    def _fail_pending(self, reason):
        pending, self.pending = self.pending, {}
        for command, _, failure, _ in pending.values():
            self._log(command + " — " + reason)
            if failure:
                failure(reason)

    def _reset_attempt(self):
        self.current_attempt = None
        self.attempt_items = []
        self.local_answers, self.confirmed_answers, self.answer_revisions = {}, {}, {}
        self.question_index = 0

    def _clear_private_workspace(self):
        self.pending.clear()
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.role_guidance.set("")
        self._reset_attempt()
        self.attempt_refreshing = False
        self.room_windows.clear()
        self.result_windows.clear()
        self._opened_room_attempts.clear()
        for child in self.root.winfo_children():
            if isinstance(child, tk.Toplevel):
                child.destroy()
        self._clear_tabs()
        for name in (
            "rooms_view",
            "classes_view",
            "homeworks_view",
            "questions_view",
            "history_view",
            "accounts_view",
            "topics_view",
            "audit_view",
            "notifications_view",
            "stats_canvas",
            "stats_data",
            "statistics_summary",
            "system_summary",
            "system_breakdowns",
            "attempt_tab",
            "question_text",
            "answer_radios",
            "answer_choice",
            "attempt_label",
            "answer_status",
            "deadline_label",
        ):
            if hasattr(self, name):
                delattr(self, name)

    def _resume_failed(self, reason):
        self.password_button.configure(state="disabled")
        self.token = self.user = self.boundary = None
        self._clear_private_workspace()
        self.identity.set("Session expired - sign in again")
        self._build_auth()
        self.status.set(reason)

    def login(self):
        username, password = self.username.get().strip(), self.password.get()
        if not username or not password:
            self.status.set("Username and password are required.")
            return
        self.send("LOGIN", {"username": username, "password": password}, self._authenticated)

    def register(self):
        return self.show_form(
            "Register student account",
            [("username", "Username", "str", "", True), ("password", "Password", "password", "", True)],
            "REGISTER",
            lambda _: self.status.set("Registration confirmed. Sign in with your new account."),
        )

    def _authenticated(self, data):
        user = data.get("user")
        boundary = boundary_for(user.get("role")) if isinstance(user, dict) else None
        if not boundary or not user.get("username") or not user.get("id"):
            self._resume_failed(
                "The server returned an unsupported actor or invalid identity. Sign in again."
            )
            return
        self._clear_private_workspace()
        self.user, self.boundary = user, boundary
        self.password_button.configure(state="normal")
        self.connection_lost = False
        self.token = data.get("token", self.token)
        self.identity.set(f"{self.user['username']}  |  {self.user['role'].title()}")
        self.password.set("")
        self._build_workspace()
        self._log("Authenticated as " + self.user["username"])
        self.root.title("Online Testing — " + self.user["username"] + " | " + self.user["role"].title())
        self.role_guidance.set(
            {
                "ADMIN": "Topics → create. Questions → review. Activity log → inspect decisions and request traces.",
                "TEACHER": "Questions → submit for review. Classes → add students. Rooms → create and start.",
                "STUDENT": "Rooms → Join selected → wait for start. Resume a saved test from History.",
            }[self.user["role"]]
        )

    @actor_action("CHANGE_PASSWORD")
    def change_password(self):
        def validate(values):
            if values.pop("repeat") != values["new_password"]:
                raise ValueError("New passwords do not match.")
            return values

        return self.show_form(
            "Change password",
            [
                ("current_password", "Current password", "password", "", True),
                ("new_password", "New password (8–128 bytes)", "password", "", True),
                ("repeat", "Repeat new password", "password", "", True),
            ],
            "CHANGE_PASSWORD",
            lambda _: self._resume_failed("Password changed. Sign in with your new password."),
            transform=validate,
            note="Changing your password signs you out. Active deadlines continue.",
        )

    def logout(self):
        if not self.user:
            return
        self.send(
            "LOGOUT",
            success=lambda _: self._resume_failed("Signed out. The server revoked this session."),
        )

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

    def _tick(self):
        self._tick_after_id = None
        if self.closed:
            return
        for request_id, (command, _, failure, started) in list(self.pending.items()):
            if time.monotonic() - started > 20:
                self.pending.pop(request_id, None)
                reason = (
                    command
                    + ": response timed out; the operation may have reached the server. Reload before explicitly retrying."
                )
                self.status.set(reason)
                self._log(reason)
                if failure:
                    failure(reason)
        if self.current_attempt:
            deadline = self.current_attempt.get("deadline_at")
            if self.current_attempt.get("status") != "ACTIVE":
                self.deadline_label.set(
                    "Attempt closed: "
                    + str(self.current_attempt.get("end_reason") or self.current_attempt.get("status"))
                )
            elif deadline is None:
                self.deadline_label.set("Untimed attempt — no server deadline.")
            else:
                seconds = max(0, math.ceil(float(deadline) - time.time()))
                self.deadline_label.set(
                    f"Server deadline: {display_time(deadline)} | Remaining: {seconds // 60:02d}:{seconds % 60:02d} (computer clock estimate)"
                    if seconds
                    else "Server deadline reached. Waiting for server finalization; this countdown never confirms submission."
                )
                if (
                    not seconds
                    and self.current_attempt.get("status") == "ACTIVE"
                    and not self.attempt_refreshing
                    and self.connection.connected
                ):
                    self.attempt_refreshing = True
                    attempt_id = self.current_attempt["id"]

                    def refreshed(data):
                        self.attempt_refreshing = False
                        if self.current_attempt and self.current_attempt["id"] == attempt_id:
                            self.current_attempt = data.get("attempt") or self.current_attempt
                            self._render_question()

                    self.send(
                        "ATTEMPT_GET",
                        {"attempt_id": attempt_id},
                        refreshed,
                        lambda _: setattr(self, "attempt_refreshing", False),
                    )
        if self.user and self.connection.connected and time.monotonic() >= self._workflow_refresh_at:
            self._workflow_refresh_at = time.monotonic() + 2
            commands = {entry[0] for entry in self.pending.values()}
            if "ROOM_DETAIL" not in commands:
                for room_id, window in list(self.room_windows.items()):
                    if window.winfo_exists():
                        if (
                            window.state() != "withdrawn"
                            and window.room_data.get("status") != "FINISHED"
                        ):
                            self.room_detail(room_id, show=False)
                    else:
                        self.room_windows.pop(room_id, None)
            if "ATTEMPT_RESULT" not in commands:
                for attempt_id, window in list(self.result_windows.items()):
                    if window.winfo_exists() and getattr(window, "watch_result", False):
                        self.review_result(attempt_id, background=True)
                    elif not window.winfo_exists():
                        self.result_windows.pop(attempt_id, None)
        self._tick_after_id = self.root.after(500, self._tick)

    def _event(self, message):
        event, data = message.get("event", "SERVER_EVENT"), message.get("data") or {}
        self._log(event.replace("_", " ").title())
        if (
            self.user
            and event in ("ACCOUNT_ROLE_CHANGED", "ACCOUNT_STATUS_CHANGED")
            and data.get("id") == self.user["id"]
            and data.get("changed") is True
        ):
            self._resume_failed("Your account changed. The server revoked this session; sign in again.")
            return
        if self.user and hasattr(self, "notifications_view"):
            self._refresh("NOTIFICATIONS_LIST", self.notifications_view)
            if event.startswith("CLASS_") and hasattr(self, "classes_view"):
                self._refresh("CLASS_LIST", self.classes_view)
            if event.startswith("HOMEWORK_") and hasattr(self, "homeworks_view"):
                self._refresh("HOMEWORK_LIST", self.homeworks_view)
            if event == "QUESTION_REVIEWED" and hasattr(self, "questions_view"):
                self._refresh("QUESTION_LIST", self.questions_view)
            if event in ("ATTEMPT_FINALIZED", "ROOM_FINISHED", "HOMEWORK_TOTAL_RELEASED") and hasattr(
                self, "history_view"
            ):
                self._refresh("HISTORY", self.history_view)
        self.status.set(
            "Server event: "
            + event.replace("_", " ").lower()
            + ". Refresh the relevant list for current state."
        )
        if (
            self.user
            and self.boundary
            and self.boundary.permits("ROOM_LIST")
            and hasattr(self, "rooms_view")
            and event.startswith("ROOM_")
        ):
            self._refresh("ROOM_LIST", self.rooms_view)
        if self.user and event.startswith("ROOM_"):
            room_id = data.get("assessment_id")
            window = self.room_windows.get(room_id)
            if window is not None and window.winfo_exists():
                self.room_detail(room_id, show=False)
            for attempt_id, result_window in list(self.result_windows.items()):
                if (
                    result_window.winfo_exists()
                    and getattr(result_window, "assessment_id", None) == room_id
                ):
                    self.review_result(attempt_id)
        if (
            self.user
            and self.boundary
            and self.boundary.permits("ATTEMPT_GET")
            and self.current_attempt
            and (
                data.get("attempt_id") == self.current_attempt["id"]
                or data.get("assessment_id") == self.current_attempt.get("assessment_id")
            )
        ):
            attempt_id = self.current_attempt["id"]

            def refreshed(result):
                if self.current_attempt and self.current_attempt["id"] == attempt_id:
                    self.current_attempt = result.get("attempt") or self.current_attempt
                    self._render_question()
                    if self.current_attempt.get("status") == "FINALIZED":
                        self.review_result(attempt_id)

            self.send("ATTEMPT_GET", {"attempt_id": attempt_id}, refreshed)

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
