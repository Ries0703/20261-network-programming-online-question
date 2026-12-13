"""Client transport tests use local TCP fixtures, never product data."""

import json
import queue
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
try:
    from client.network import MAX_FRAME_BYTES, ClientConnection
except ImportError:
    ClientConnection = None
    MAX_FRAME_BYTES = 1024 * 1024


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(ClientConnection, "The TCP client transport must exist")
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.listener.settimeout(3)
        self.client = ClientConnection()
        self.errors = []

    def tearDown(self):
        if hasattr(self, "client"):
            self.client.close()
        if hasattr(self, "listener"):
            self.listener.close()

    def serve(self, action):
        def run():
            try:
                sock, _ = self.listener.accept()
                with sock:
                    action(sock)
            except Exception as exc:
                self.errors.append(exc)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.client.connect(*self.listener.getsockname())
        return thread

    def wait_messages(self, count):
        messages = []
        deadline = time.monotonic() + 3
        while len(messages) < count and time.monotonic() < deadline:
            try:
                messages.append(self.client.messages.get(timeout=0.1))
            except queue.Empty:
                pass
        self.assertGreaterEqual(len(messages), count, messages)
        return messages

    def test_split_frames_events_and_correlated_responses(self):
        requests = []

        def action(sock):
            stream = sock.makefile("rb")
            requests.extend(json.loads(stream.readline()) for _ in range(2))
            payload = (
                json.dumps({"type": "EVENT", "event": "ROOM_STARTED", "data": {"assessment_id": 7}})
                + "\n"
                + json.dumps(
                    {
                        "type": "RESPONSE",
                        "request_id": requests[1]["request_id"],
                        "ok": True,
                        "data": {"second": True},
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "type": "RESPONSE",
                        "request_id": requests[0]["request_id"],
                        "ok": False,
                        "error": {"code": "FORBIDDEN", "message": "Denied"},
                    }
                )
                + "\n"
            ).encode()
            sock.sendall(payload[:9])
            sock.sendall(payload[9:])
            time.sleep(0.1)

        thread = self.serve(action)
        first = self.client.request("WHOAMI", {})
        second = self.client.request("ROOM_LIST", {})
        messages = self.wait_messages(3)
        self.assertEqual([m["type"] for m in messages], ["EVENT", "RESPONSE", "RESPONSE"])
        self.assertEqual(messages[1]["request_id"], second)
        self.assertEqual(messages[2]["request_id"], first)
        self.assertEqual(requests[0]["data"], {})
        self.assertEqual(requests[0]["type"], "WHOAMI")
        self.assertFalse(messages[2]["ok"])
        thread.join(2)
        self.assertEqual(self.errors, [])

    def test_disconnect_is_explicit_and_never_fakes_saved_response(self):
        def action(sock):
            sock.recv(4096)

        self.serve(action)
        self.client.request("ANSWER_SET", {"attempt_id": 1, "question_id": 2, "choice": "A"})
        message = self.wait_messages(1)[0]
        self.assertEqual(message["type"], "DISCONNECTED")
        self.assertFalse(self.client.connected)
        self.assertIn("connection", message["message"].lower())
        with self.assertRaises(ConnectionError):
            self.client.request("ANSWER_SET", {})

    def test_oversized_unterminated_inbound_frame_is_rejected(self):
        def action(sock):
            sock.sendall(b"x" * (MAX_FRAME_BYTES + 1))
            time.sleep(0.1)

        self.serve(action)
        message = self.wait_messages(1)[0]
        self.assertEqual(message["type"], "DISCONNECTED")
        self.assertIn("frame", message["message"].lower())

    def test_outbound_limit_and_malformed_json(self):
        def action(sock):
            sock.sendall(b"{bad json}\n")
            time.sleep(0.1)

        self.serve(action)
        message = self.wait_messages(1)[0]
        self.assertEqual(message["type"], "DISCONNECTED")
        self.assertIn("protocol", message["message"].lower())

    def test_outbound_frame_limit_is_checked_before_queueing(self):
        def action(sock):
            sock.recv(1024)

        thread = self.serve(action)
        with self.assertRaisesRegex(ValueError, "frame limit"):
            self.client.request("QUESTION_CREATE", {"prompt": "x" * MAX_FRAME_BYTES})
        self.client.close()
        thread.join(2)
        self.assertEqual(self.errors, [])


class NativeClientTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / "client/app.py").is_file(), "Restore the native direct TCP client")
        try:
            import tkinter as tk

            from client.app import TestingApp
        except ImportError as exc:
            self.skipTest("Tk is unavailable: " + str(exc))
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest("Tk display unavailable: " + str(exc))
        self.root.withdraw()
        self.app = TestingApp(self.root)

    def tearDown(self):
        if hasattr(self, "app"):
            if not self.app.closed:
                self.root.update_idletasks()
            self.app.close()

    def login_fixture(self, role="STUDENT"):
        self.app._authenticated({"user": {"id": 44, "username": "Widget unit account", "role": role}})

    def tabs(self):
        return [self.app.notebook.tab(tab, "text") for tab in self.app.notebook.tabs()]

    def test_native_role_tabs_and_remote_default(self):
        self.assertEqual(self.app.host.get(), "127.0.0.1")
        self.assertEqual(self.app.port.get(), "5051")
        expected = {
            "ADMIN": [
                "System overview",
                "Accounts",
                "Topics",
                "Questions",
                "Activity log",
                "Notifications",
            ],
            "TEACHER": [
                "Classes",
                "Homework",
                "Rooms",
                "Questions",
                "Student results",
                "Class statistics",
                "Notifications",
            ],
            "STUDENT": [
                "Practice",
                "Rooms",
                "Classes",
                "Homework",
                "History",
                "Statistics",
                "Current attempt",
                "Notifications",
            ],
        }
        for role, names in expected.items():
            with self.subTest(role=role):
                self.login_fixture(role)
                self.assertEqual(self.tabs(), names)

    def test_unknown_role_fails_closed_and_erases_private_workspace(self):
        self.login_fixture("STUDENT")
        self.app.current_attempt = {"id": 71}
        self.app.attempt_items = [{"prompt": "private"}]
        self.login_fixture("UNKNOWN")
        self.assertEqual(self.tabs(), ["Sign in"])
        self.assertIsNone(self.app.user)
        self.assertEqual(self.app.attempt_items, [])

    def test_wrong_actor_methods_stop_before_accessing_private_widgets(self):
        self.login_fixture("ADMIN")
        for name in (
            "start_practice",
            "join_room",
            "start_homework",
            "resume_history",
            "refresh_statistics",
        ):
            with self.subTest(method=name), patch.object(self.app, "send") as send:
                getattr(self.app, name)()
                send.assert_not_called()
        self.login_fixture("TEACHER")
        for name in (
            "start_practice",
            "join_room",
            "resume_history",
            "start_homework",
            "submit_attempt",
        ):
            with self.subTest(method=name), patch.object(self.app, "send") as send:
                getattr(self.app, name)()
                send.assert_not_called()
        self.login_fixture("STUDENT")
        with patch.object(self.app, "send") as send:
            self.app.review_question()
            self.app.create_question()
            send.assert_not_called()

    def test_teacher_rooms_and_results_have_no_participation_actions(self):
        self.login_fixture("TEACHER")

        def labels(widget):
            result = []
            for child in widget.winfo_children():
                if child.winfo_class() == "TButton":
                    result.append(child.cget("text"))
                result.extend(labels(child))
            return result

        actions = labels(self.app.notebook)
        self.assertNotIn("Join selected", actions)
        self.assertNotIn("Join by ID / code", actions)
        self.assertNotIn("Resume active attempt", actions)
        self.assertNotIn("Start / resume selected", actions)

    def test_unauthenticated_any_response_clears_pending_forms_and_attempt(self):
        self.login_fixture("STUDENT")
        self.app.current_attempt = {"id": 7}
        self.app.attempt_items = [{"prompt": "private"}]
        form = self.app.show_form("Private form", [], "PRACTICE_START", lambda _: None)
        self.app.pending = {
            "bad": ("HISTORY", None, None, time.monotonic()),
            "other": ("ROOM_LIST", None, None, time.monotonic()),
        }
        self.app.messages.put(
            {
                "type": "RESPONSE",
                "request_id": "bad",
                "ok": False,
                "error": {"code": "UNAUTHENTICATED", "message": "Session revoked"},
            }
        )
        self.root.after_cancel(self.app._drain_after_id)
        self.app._drain_messages()
        self.assertIsNone(self.app.user)
        self.assertEqual(self.app.pending, {})
        self.assertEqual(self.app.attempt_items, [])
        self.assertEqual(self.tabs(), ["Sign in"])
        self.assertFalse(form.winfo_exists())

    def test_admin_room_event_does_not_touch_missing_room_widgets(self):
        self.login_fixture("ADMIN")
        with patch.object(self.app, "send") as send:
            self.app._event({"event": "ROOM_STARTED", "data": {"assessment_id": 21}})
            self.assertNotIn("ROOM_LIST", [call.args[0] for call in send.call_args_list])

    def test_admin_account_forms_use_selected_row_enum_boolean_and_reason(self):
        self.login_fixture("ADMIN")
        self.app.accounts_view.set_rows(
            [{"id": 99, "username": "Selected account", "role": "STUDENT", "active": True}]
        )
        self.app.accounts_view.tree.selection_set("0")
        form = self.app.change_account_role()
        self.assertNotIn("user_id", form.form_widgets)
        self.assertEqual(
            tuple(form.form_widgets["role"].cget("values")), ("ADMIN", "TEACHER", "STUDENT")
        )
        calls = []
        self.app.send = lambda command, data=None, success=None, failure=None: calls.append(
            (command, data, success)
        )
        form.form_widgets["role"].set("TEACHER")
        form.form_widgets["reason"].insert("1.0", "Teaching assignment")
        with patch("tkinter.messagebox.askyesno", return_value=True):
            form.submit_form()
        self.assertEqual(
            calls[0][:2],
            ("ACCOUNT_ROLE_SET", {"user_id": 99, "role": "TEACHER", "reason": "Teaching assignment"}),
        )
        form.destroy()
        form = self.app.change_account_active()
        form.form_widgets["active"].set("False")
        form.form_widgets["reason"].insert("1.0", "Requested lock")
        with patch("tkinter.messagebox.askyesno", return_value=True):
            form.submit_form()
        self.assertIs(calls[-1][1]["active"], False)
        self.assertEqual(calls[-1][1]["user_id"], 99)

    def test_admin_self_noop_preserves_workspace_actual_change_signs_out(self):
        self.login_fixture("ADMIN")
        self.app._account_changed({"id": 44, "role": "ADMIN", "active": True, "changed": False})
        self.assertIn("Accounts", self.tabs())
        self.app._account_changed({"id": 44, "role": "TEACHER", "active": True, "changed": True})
        self.assertEqual(self.tabs(), ["Sign in"])
        self.assertIsNone(self.app.user)

    def test_admin_system_overview_displays_only_server_counters(self):
        self.login_fixture("ADMIN")
        calls = []
        self.app.send = lambda command, data=None, success=None, failure=None: calls.append(
            (command, success)
        )
        self.app.refresh_system()
        self.assertEqual(calls[0][0], "SYSTEM_STATS")
        calls[0][1](
            {
                "users_total": 12,
                "users_active": 8,
                "pending_questions": 3,
                "users_by_role": [{"role": "ADMIN", "count": 2}],
            }
        )
        self.assertIn("Users Total: 12", self.app.system_summary.get())
        self.assertIn("Users Active: 8", self.app.system_summary.get())
        self.assertEqual(
            list(self.app.system_breakdowns.rows.values()),
            [{"group": "Users By Role", "category": "ADMIN", "count": 2}],
        )

    def test_account_revocation_event_clears_private_workspace_immediately(self):
        self.login_fixture("TEACHER")
        self.app._event(
            {
                "event": "ACCOUNT_ROLE_CHANGED",
                "data": {"id": 44, "role": "STUDENT", "active": True, "changed": True},
            }
        )
        self.assertEqual(self.tabs(), ["Sign in"])
        self.assertIsNone(self.app.user)

    def test_teacher_questions_show_own_contributions(self):
        self.login_fixture("TEACHER")
        calls = []
        self.app.send = lambda command, data=None, success=None, failure=None: calls.append(success)
        self.app._refresh("QUESTION_LIST", self.app.questions_view)
        calls[0](
            {"items": [{"id": 1, "creator_id": 44}, {"id": 2, "creator_id": 99, "status": "APPROVED"}]}
        )
        self.assertEqual([row["id"] for row in self.app.questions_view.rows.values()], [1])

    def test_student_can_only_start_or_end_owned_personal_room(self):
        self.login_fixture("STUDENT")
        self.app.rooms_view.set_rows([{"id": 9, "owner_id": 99}])
        self.app.rooms_view.tree.selection_set("0")
        with patch.object(self.app, "send") as send:
            self.app.room_action("ROOM_START")
            send.assert_not_called()

    def test_question_topic_is_fetched_from_server_before_form(self):
        self.login_fixture("TEACHER")
        calls = []
        self.app.send = lambda command, data=None, success=None, failure=None: calls.append(
            (command, data, success)
        )
        self.app.create_question()
        self.assertEqual(calls[0][0], "TOPICS_LIST")
        calls[0][2]({"items": []})
        self.assertFalse([w for w in self.root.winfo_children() if hasattr(w, "form_widgets")])
        self.assertIn("topic", self.app.status.get().lower())

    def test_selected_public_room_join_uses_selected_id_without_form(self):
        self.login_fixture("STUDENT")
        self.app.rooms_view.set_rows([{"id": 21, "title": "Chosen room", "privacy": "PUBLIC"}])
        self.app.rooms_view.tree.selection_set("0")
        calls = []
        self.app.send = lambda command, data=None, success=None, failure=None: calls.append(
            (command, data, success)
        )
        self.app.join_room()
        self.assertEqual(calls[0][:2], ("ROOM_JOIN", {"assessment_id": 21}))
        self.assertFalse(
            [window for window in self.root.winfo_children() if hasattr(window, "form_widgets")]
        )
        with patch.object(self.app, "room_detail") as detail:
            calls[0][2]({"assessment_id": 21, "joined": True})
            detail.assert_called_once_with(21)

    def test_teacher_room_class_picker_maps_server_name_to_id(self):
        self.login_fixture("TEACHER")
        calls = []
        self.app.send = lambda command, data=None, success=None, failure=None: calls.append(
            (command, data, success)
        )
        self.app.create_room()
        self.assertEqual(calls[0][0], "CLASS_LIST")
        calls[0][2](
            {
                "items": [
                    {"id": 81, "name": "My real class", "owner_id": 44},
                    {"id": 82, "name": "Other teacher", "owner_id": 99},
                ]
            }
        )
        form = next(window for window in self.root.winfo_children() if hasattr(window, "form_widgets"))
        self.assertEqual(
            tuple(form.form_widgets["class_id"].cget("values")), ("",) + ("My real class · #81",)
        )
        form.form_widgets["class_id"].set("My real class · #81")
        form.form_widgets["title"].insert(0, "My real room")
        form.submit_form()
        self.assertEqual(calls[-1][0], "QUESTION_POOL_STATS")
        calls[-1][2](
            {"items": [dict(topic_id=71, name="Real topic", easy=5, medium=5, hard=5, total=15)]}
        )
        wizard = next(w for w in form.winfo_children() if hasattr(w, "preview_button"))
        wizard.preview_button.invoke()
        self.assertEqual(calls[-1][0], "BLUEPRINT_PREVIEW")
        self.assertEqual(calls[-1][1]["topic_ids"], [71])
        plan = dict(calls[-1][1], blueprint=[dict(topic_id=71, easy=2, medium=2, hard=1)])
        calls[-1][2](plan)
        wizard.confirm_button.invoke()
        self.assertEqual(calls[-1][0], "ROOM_CREATE")
        self.assertEqual(calls[-1][1]["class_id"], 81)
        self.assertEqual(calls[-1][1]["selection"], plan)

    def test_waiting_student_auto_opens_own_room_paper_once(self):
        self.login_fixture("STUDENT")
        replies = [
            {
                "room": {"title": "Watched room", "status": "WAITING", "owner_id": 99},
                "members": [{"user_id": 44, "username": "Me"}],
                "own_attempt_id": None,
            },
            {
                "room": {"title": "Watched room", "status": "ONGOING", "owner_id": 99},
                "members": [{"user_id": 44, "username": "Me"}],
                "own_attempt_id": 91,
            },
        ]
        self.app.send = lambda command, data=None, success=None, failure=None: success(replies[0])
        with patch.object(self.app, "open_attempt") as opened:
            self.app.room_detail(21)
            opened.assert_not_called()
            replies.pop(0)
            self.app.room_detail(21)
            self.app.room_detail(21)
            opened.assert_called_once_with(91)
            self.assertEqual(len(self.app.room_windows), 1)

    def test_answer_autosave_waits_for_ack_and_preserves_later_choice(self):
        self.login_fixture()
        self.app.current_attempt = {"id": 7, "status": "ACTIVE", "mode": "PRACTICE", "deadline_at": None}
        self.app.attempt_items = [
            {
                "question_id": 101,
                "prompt": "Unit widget prompt",
                "choices": dict.fromkeys("ABCD", "Unit choice"),
            }
        ]
        self.app._render_question()
        calls = []
        self.app.send = lambda command, data=None, success=None, failure=None: calls.append(
            (command, data, success, failure)
        )
        self.app.answer_choice.set("A")
        self.app.answer_changed()
        self.assertEqual(calls[0][0], "ANSWER_SET")
        self.assertEqual(self.app.confirmed_answers, {})
        self.app.answer_choice.set("B")
        self.app.answer_changed()
        calls[0][2]({})
        self.assertEqual(self.app.local_answers[101], "B")
        self.assertIn("latest", self.app.answer_status.get())
        calls[1][2]({})
        self.assertEqual(self.app.confirmed_answers[101], "B")

    def test_destroyed_form_releases_tk_variable_on_gui_thread(self):
        import weakref

        self.login_fixture("ADMIN")
        form = self.app.create_topic()
        error = weakref.ref(form.form_error)
        self.assertIsNotNone(error())
        form.destroy()
        self.assertIsNone(form.form_error)
        self.assertIsNone(form.submit_form)
        self.assertEqual(form.form_widgets, {})
        self.assertIsNone(error(), "Destroyed form must not retain a Tk variable until worker-thread GC")

    def test_connection_loss_remains_visible_and_prevents_offline_answer_changes(self):
        self.login_fixture()
        self.app.current_attempt = {"id": 7, "status": "ACTIVE", "mode": "ROOM"}
        self.app.attempt_items = [
            {"question_id": 101, "prompt": "Saved paper", "choices": dict.fromkeys("ABCD", "Choice")}
        ]
        self.app.local_answers = {101: "A"}
        self.app.confirmed_answers = {101: "A"}
        self.app._render_question()
        self.app.messages.put({"type": "DISCONNECTED", "message": "Server connection closed."})
        self.root.after_cancel(self.app._drain_after_id)
        self.app._drain_messages()
        self.assertIn("Disconnected", self.app.connection_notice.get())
        self.assertIn("Connect / reconnect", self.app.connection_notice.get())
        self.assertTrue(all(str(radio["state"]) == "disabled" for radio in self.app.answer_radios))
        with patch.object(self.app, "send") as send:
            self.app.answer_choice.set("B")
            self.app.answer_changed()
            send.assert_not_called()
        self.assertEqual(self.app.local_answers, {101: "A"})
        self.assertEqual(self.app.confirmed_answers, {101: "A"})
        self.app.status.set("Unrelated notification")
        self.assertIn("Disconnected", self.app.connection_notice.get())

    def test_close_cancels_timers_and_is_idempotent(self):
        self.root.update_idletasks()
        self.app.close()
        self.assertEqual(self.root.tk.splitlist(self.root.tk.call("after", "info")), ())
        self.app.close()

    def test_homework_late_warning_uses_server_ping_and_decline_sends_no_start(self):
        self.login_fixture()
        self.app.homeworks_view.set_rows(
            [{"id": 21, "title": "Unit timing", "duration_seconds": 60, "due_at": 1015}]
        )
        self.app.homeworks_view.tree.selection_set("0")
        calls = []
        self.app.send = lambda command, data=None, success=None, failure=None: calls.append(
            (command, data, success)
        )
        with patch("tkinter.messagebox.askyesno", return_value=False) as confirm:
            self.app.start_homework()
            self.assertEqual(calls[0][0], "PING")
            calls[0][2]({"server_time": 1000})
            self.assertIn("15 seconds", confirm.call_args.args[1])
            self.assertEqual(len(calls), 1)

    def test_homework_accept_and_normal_start_keep_fresh_server_validation(self):
        self.login_fixture()
        for due, expects_warning in ((1015, True), (1200, False)):
            with self.subTest(due=due):
                self.app.homeworks_view.set_rows(
                    [{"id": 21, "title": "Unit timing", "duration_seconds": 60, "due_at": due}]
                )
                self.app.homeworks_view.tree.selection_set("0")
                calls = []
                self.app.send = lambda command, data=None, success=None, failure=None: calls.append(
                    (command, data, success)
                )
                with patch("tkinter.messagebox.askyesno", return_value=True) as confirm:
                    self.app.start_homework()
                    self.assertEqual([call[0] for call in calls], ["PING"])
                    calls[0][2]({"server_time": 1000})
                    self.assertEqual([call[0] for call in calls], ["PING", "HOMEWORK_START"])
                    self.assertEqual(confirm.called, expects_warning)

    def test_active_homework_resumes_without_new_quota_or_warning(self):
        self.login_fixture()
        self.app.homeworks_view.set_rows([{"id": 21, "own_attempt_id": 81}])
        self.app.homeworks_view.tree.selection_set("0")
        opened = []
        self.app.open_attempt = opened.append
        with patch.object(self.app, "send") as send:
            self.app.start_homework()
            self.assertEqual(opened, [81])
            send.assert_not_called()

    def test_new_login_erases_other_users_local_attempt_content(self):
        self.app.attempt_items = [{"question_id": 111, "prompt": "Previous user unit fixture"}]
        self.app.local_answers = {111: "D"}
        self.app.confirmed_answers = {111: "D"}
        self.login_fixture()
        self.assertEqual(self.app.attempt_items, [])
        self.assertEqual(self.app.local_answers, {})
        self.assertEqual(self.app.confirmed_answers, {})
