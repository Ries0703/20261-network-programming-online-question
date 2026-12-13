import tkinter as tk
from tkinter import ttk

from client.shared.boundaries import boundary_for
from client.shared.widgets import actor_action


class SessionViews:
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

    def _reset_attempt(self):
        self.current_attempt = None
        self.attempt_items = []
        self.local_answers, self.confirmed_answers, self.answer_revisions = {}, {}, {}
        self.question_index = 0

    def _clear_private_workspace(self):
        # Khi đổi tài khoản, cả cửa sổ phụ và callback cũ đều có thể còn giữ dữ liệu của người trước.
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
