import tkinter as tk
from tkinter import ttk

from client.shared.widgets import RecordsView, actor_action, display_value


class AdminViews:
    def _system_tab(self):
        tab, tools = self._tab(
            "System overview",
            "Operational counters from the server, covering accounts, content and assessments.",
        )
        self._button(tools, "Refresh system overview", self.refresh_system)
        self.system_summary = tk.StringVar(
            self.root, value="Waiting for operational counters from the server."
        )
        ttk.Label(tab, textvariable=self.system_summary, wraplength=1000, style="Title.TLabel").pack(
            anchor="w", pady=15
        )
        self.system_breakdowns = RecordsView(tab, ("group", "category", "count"))
        self.system_breakdowns.pack(fill="both", expand=True)
        self.refresh_system()

    @actor_action("SYSTEM_STATS")
    def refresh_system(self):
        def loaded(data):
            fields = (
                "users_total",
                "users_active",
                "pending_questions",
                "classes_total",
                "questions_total",
                "rooms_waiting",
                "rooms_ongoing",
                "attempts_total",
            )
            self.system_summary.set(
                "\n".join(
                    key.replace("_", " ").title() + ": " + display_value(key, data.get(key))
                    for key in fields
                )
            )
            rows = []
            for group, category in (
                ("users_by_role", "role"),
                ("questions_by_status", "status"),
                ("assessments_by_mode", "mode"),
            ):
                rows.extend(
                    {
                        "group": group.replace("_", " ").title(),
                        "category": row.get(category),
                        "count": row.get("count"),
                    }
                    for row in data.get(group, [])
                )
            self.system_breakdowns.set_rows(rows)

        self.send("SYSTEM_STATS", success=loaded)

    def _accounts_tab(self):
        tab, tools = self._tab(
            "Accounts",
            "Select a server account to change role or active status. The server checks handover, active attempts and the last active Admin.",
        )
        self.accounts_view = RecordsView(
            tab,
            (
                "id",
                "username",
                "role",
                "active",
                "created_at",
                "owned_classes",
                "owned_assessments",
                "active_attempts",
            ),
        )
        self.accounts_view.pack(fill="both", expand=True)
        self._button(
            tools, "Refresh accounts", lambda: self._refresh("ACCOUNTS_LIST", self.accounts_view)
        )
        self._button(tools, "Change selected role", self.change_account_role)
        self._button(tools, "Change selected active status", self.change_account_active)
        self._refresh("ACCOUNTS_LIST", self.accounts_view)

    @actor_action("ACCOUNT_ROLE_SET")
    def change_account_role(self):
        row = self._selected(self.accounts_view)
        if not row:
            return
        return self.show_form(
            "Change role - " + row["username"],
            [
                ("role", "Role", ("ADMIN", "TEACHER", "STUDENT"), row["role"], True),
                ("reason", "Reason", "text", "", True),
            ],
            "ACCOUNT_ROLE_SET",
            self._account_changed,
            fixed={"user_id": row["id"]},
            note="Account #" + str(row["id"]) + ". A role change revokes existing sessions.",
            confirm="Confirm this account role decision and revoke existing sessions if the role changes?",
        )

    @actor_action("ACCOUNT_ACTIVE_SET")
    def change_account_active(self):
        row = self._selected(self.accounts_view)
        if not row:
            return
        return self.show_form(
            "Change active status - " + row["username"],
            [
                ("active", "Active", ("True", "False"), str(bool(row["active"])), True),
                ("reason", "Reason", "text", "", True),
            ],
            "ACCOUNT_ACTIVE_SET",
            self._account_changed,
            fixed={"user_id": row["id"]},
            transform=lambda values: dict(values, active=values["active"] == "True"),
            note="Account #"
            + str(row["id"])
            + ". Locking revokes sessions immediately. Unlocking requires a fresh login.",
            confirm="Confirm this account active status decision? Locking immediately revokes existing sessions.",
        )

    def _account_changed(self, result):
        if (
            self.user
            and result.get("id") == self.user["id"]
            and (result.get("changed") is True or result.get("session_revoked") is True)
        ):
            self._resume_failed("Your account changed. The server revoked this session; sign in again.")
            return
        self.status.set(
            "Account decision confirmed by the server."
            if result.get("changed")
            else "Server confirmed that the account already has this setting."
        )
        self._refresh("ACCOUNTS_LIST", self.accounts_view)
        self._refresh("AUDIT_LIST", self.audit_view)

    def _audit_tab(self):
        tab, tools = self._tab(
            "Activity log", "Latest server audit decisions, including account changes and their reasons."
        )
        self.audit_view = RecordsView(
            tab, ("id", "actor_id", "actor_username", "action", "resource_id", "detail", "created_at")
        )
        self.audit_view.pack(fill="both", expand=True)
        self._button(tools, "Request traces", self.show_traces)
        self._button(tools, "Refresh activity log", lambda: self._refresh("AUDIT_LIST", self.audit_view))
        self._button(
            tools,
            "View selected decision",
            lambda: self.show_selected_details(self.audit_view, "Audit decision"),
        )
        self._refresh("AUDIT_LIST", self.audit_view)

    @actor_action("TRACES_LIST")
    def show_traces(self):
        window = tk.Toplevel(self.root)
        window.title("Request traces")
        window.geometry(f"{min(1050, self.root.winfo_screenwidth() - 40)}x540")
        body = ttk.Frame(window, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Request traces", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            body,
            text="Filter retained requests by exact value. Use trace # from the client log. Times are local.",
        ).pack(anchor="w", pady=6)
        filters = ttk.Frame(body)
        filters.pack(fill="x")
        fields = {}
        for i, (key, label, width) in enumerate(
            [
                ("trace_id", "Trace #", 9),
                ("user_id", "User ID", 9),
                ("command", "Command", 22),
                ("result", "Result code", 22),
            ]
        ):
            ttk.Label(filters, text=label).grid(row=0, column=i, sticky="w")
            fields[key] = ttk.Entry(filters, width=width)
            fields[key].grid(row=1, column=i, padx=(0, 8))
        status = ttk.Label(body, wraplength=850)
        status.pack(fill="x", pady=8)
        view = RecordsView(
            body, ("id", "created_at", "user_id", "command", "request_id", "result", "duration_ms")
        )
        view.pack(fill="both", expand=True)
        for key, width in zip(view.columns, (70, 155, 70, 190, 90, 185, 108)):
            view.tree.column(key, width=width, minwidth=width)
        view.tree.heading("id", text="Trace #")

        def reload():
            args = {}
            for key, entry in fields.items():
                value = entry.get().strip().upper()
                if value and key.endswith("_id"):
                    if not value.isascii() or not value.isdigit() or len(value) > 15:
                        status.configure(text="Enter a numeric trace or user ID.")
                        return
                    value = int(value)
                if value != "":
                    args[key] = value

            def loaded(data):
                if not window.winfo_exists():
                    return
                view.set_rows(data["items"])
                status.configure(
                    text=f"Showing {len(data['items'])} of {data['total']} matches    Errors: {data['errors']}    "
                    f"Mean: {data['avg_duration_ms'] or 0:.2f} ms    Max: {data['max_duration_ms'] or 0:.2f} ms"
                )

            self.send(
                "TRACES_LIST",
                args,
                loaded,
                lambda err: window.winfo_exists() and status.configure(text=err),
            )

        def clear():
            for entry in fields.values():
                entry.delete(0, "end")
            reload()

        ttk.Button(filters, text="Search", command=reload).grid(row=1, column=4)
        ttk.Button(filters, text="Reset", command=clear).grid(row=1, column=5)
        window.bind("<Return>", lambda _: reload())
        window.trace_fields, window.trace_view, window.trace_summary = fields, view, status
        reload()
        return window
