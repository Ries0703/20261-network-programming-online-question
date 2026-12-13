import json

from api_client import ApiError, ServerCase


class AuthTransport(ServerCase):
    def test_new_session_revokes_old_editing_connection(self):
        first = self.client(user="student1")
        started = first.call("PRACTICE_START", question_count=1, duration_seconds=None)
        attempt_id = started["attempt_id"]
        question_id = first.call("ATTEMPT_GET", attempt_id=attempt_id)["items"][0]["question_id"]
        second = self.client(user="student1")
        old = first.raw("ANSWER_SET", attempt_id=attempt_id, question_id=question_id, choice="A")
        self.assertFalse(old["ok"])
        self.assertEqual(old["error"]["code"], "UNAUTHENTICATED")
        second.call("ANSWER_SET", attempt_id=attempt_id, question_id=question_id, choice="B")
        saved = second.call("ATTEMPT_GET", attempt_id=attempt_id)["answers"]
        self.assertEqual(saved[0]["choice"], "B")

    def test_login_authority_and_resume_after_restart(self):
        c = self.client()
        with self.assertRaises(ApiError) as caught:
            c.call("WHOAMI")
        self.assertEqual(caught.exception.code, "UNAUTHENTICATED")
        with self.assertRaises(ApiError):
            c.call("LOGIN", username="teacher", password="wrong")
        login = c.call("LOGIN", username="teacher", password="Demo123!")
        self.assertEqual(login["user"]["role"], "TEACHER")
        token = login["token"]
        self.restart()
        c = self.client()
        resumed = c.call("AUTH_RESUME", token=token)
        self.assertEqual(resumed["user"]["username"], "teacher")
        c.call("LOGOUT")
        with self.assertRaises(ApiError):
            c.call("AUTH_RESUME", token=token)

    def test_registration_never_grants_client_requested_role(self):
        c = self.client()
        c.call("REGISTER", username="newlearner", password="StrongDemo1!", role="ADMIN")
        user = c.call("LOGIN", username="newlearner", password="StrongDemo1!")["user"]
        self.assertEqual(user["role"], "STUDENT")
        with self.assertRaises(ApiError):
            c.call("QUESTION_REVIEW", question_id=1, decision="APPROVED")

    def test_fragmented_coalesced_and_malformed_json_frames(self):
        c = self.client()
        one = json.dumps({"type": "PING", "request_id": 11, "data": {}}).encode() + b"\n"
        two = json.dumps({"type": "PING", "request_id": 12, "data": {}}).encode() + b"\n"
        c.socket.sendall(one[:5])
        c.socket.sendall(one[5:] + two)
        a, b = json.loads(c.stream.readline()), json.loads(c.stream.readline())
        self.assertEqual([a["request_id"], b["request_id"]], [11, 12])
        self.assertTrue(a["ok"] and b["ok"])
        c.socket.sendall(b"{not JSON}\n")
        error = json.loads(c.stream.readline())
        self.assertEqual(error["error"]["code"], "BAD_REQUEST")
        c.socket.sendall(b'{"type":"PING","request_id":13,"data":{}}\n')
        self.assertTrue(json.loads(c.stream.readline())["ok"])

    def test_oversized_frame_is_bounded_and_server_remains_alive(self):
        c = self.client()
        c.socket.sendall(b"x" * (1024 * 1024 + 1))
        response = json.loads(c.stream.readline())
        self.assertEqual(response["error"]["code"], "FRAME_TOO_LARGE")
        self.assertTrue(self.client().call("PING")["pong"])
