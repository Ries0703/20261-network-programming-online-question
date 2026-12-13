"""Client transport tests use local TCP fixtures, never product data."""

import json
import queue
import socket
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
try:
    from client.shared.network import MAX_FRAME_BYTES, ClientConnection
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
