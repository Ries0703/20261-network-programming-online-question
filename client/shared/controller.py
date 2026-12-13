import math
import queue
import threading
import time

from client.shared.boundaries import PUBLIC
from client.shared.widgets import display_time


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


class ClientController:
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
        # Token chỉ thuộc máy chủ đã cấp nó, kể cả khi người dùng đổi host trên cùng cửa sổ.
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
        # Chỉ luồng Tk cập nhật widget. EVENT có thể tới giữa hai RESPONSE.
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
