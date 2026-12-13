"""Actual subprocess/TCP harness shared by application integration tests."""

import json
import os
import select
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = Path(os.environ.get("APP_SERVER", str(ROOT / "build/testing-server"))).resolve()


class ApiError(Exception):
    def __init__(self, error):
        self.code = error.get("code", "UNKNOWN")
        self.message = error.get("message", "Request failed")
        super().__init__(f"{self.code}: {self.message}")


class APIClient:
    def __init__(self, port, host="127.0.0.1"):
        self.socket = socket.create_connection((host, port), timeout=8)
        self.stream = self.socket.makefile("rb")
        self.counter = 0
        self.events = []

    def raw(self, kind, **data):
        self.counter += 1
        request = {"type": kind, "request_id": self.counter, "data": data}
        self.socket.sendall((json.dumps(request, separators=(",", ":")) + "\n").encode())
        while True:
            line = self.stream.readline(1024 * 1024 + 2)
            if not line:
                raise ConnectionError("Server closed the connection")
            result = json.loads(line)
            if result.get("type") == "EVENT":
                self.events.append(result)
                continue
            if result.get("request_id") != self.counter:
                raise AssertionError(f"Unmatched response: {result}")
            return result

    def call(self, kind, **data):
        response = self.raw(kind, **data)
        if not response.get("ok"):
            raise ApiError(response["error"])
        return response.get("data")

    def close(self):
        try:
            self.socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.stream.close()
        self.socket.close()


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SERVER.is_file(), "C application server not built yet")
        self.temp = tempfile.TemporaryDirectory(prefix="testing-app-test-")
        self.db_path = str(Path(self.temp.name) / "test.sqlite3")
        self.clients = []
        self.server = None
        self.log = None
        self.addCleanup(self._cleanup)
        sys.path.insert(0, str(ROOT))
        from tools.generate_demo_data import generate_database

        generate_database(
            self.db_path,
            seed=20226031,
            questions=24,
            students=2,
            teachers=2,
            fixtures_only=True,
            password="Demo123!",
        )
        self._start()

    def _start(self):
        self.log = open(Path(self.temp.name) / "server.log", "a+", encoding="utf-8")
        self.server = subprocess.Popen(
            [str(SERVER), "--db", self.db_path, "--port", "0"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=self.log,
            text=True,
        )
        if not select.select([self.server.stdout], [], [], 25)[0]:
            self.server.kill()
            out, _ = self.server.communicate()
            self.log.seek(0)
            self.fail(f"Server did not start: {out} {self.log.read()}")
        line = self.server.stdout.readline().strip()
        if not line.startswith("LISTENING "):
            self.server.kill()
            self.server.communicate()
            self.log.seek(0)
            self.fail(f"Bad startup line {line!r}: {self.log.read()}")
        self.port = int(line.split()[1])

    def client(self, user=None):
        client = APIClient(self.port)
        self.clients.append(client)
        if user:
            client.call("LOGIN", username=user, password="Demo123!")
        return client

    def _stop(self):
        for c in self.clients:
            c.close()
        self.clients.clear()
        if self.server and self.server.poll() is None:
            self.server.terminate()
            try:
                self.server.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                self.server.kill()
                self.server.communicate()
        error = None
        if self.server and self.server.returncode not in (None, 0):
            if self.log:
                self.log.seek(0)
                error = f"Server exited with {self.server.returncode}: {self.log.read()[-6000:]}"
        if self.log:
            self.log.close()
            self.log = None
        if error:
            self.fail(error)

    def restart(self):
        self._stop()
        self._start()

    def _cleanup(self):
        try:
            self._stop()
        finally:
            self.temp.cleanup()
