"""Direct desktop-client JSONL sockets, with bounded frames and correlated replies."""

import json
import queue
import socket
import threading

MAX_FRAME_BYTES = 1024 * 1024


class ClientConnection:
    def __init__(self, messages=None):
        self.messages = messages if messages is not None else queue.Queue()
        self._socket = None
        self._lock = threading.Lock()
        self._next_id = 1
        self._generation = 0
        self._outgoing = None

    @property
    def connected(self):
        with self._lock:
            return self._socket is not None

    def connect(self, host, port):
        """May block on DNS/connect: the GUI calls this in its connector thread."""
        self.close()
        sock = socket.create_connection((host, int(port)), timeout=5)
        sock.settimeout(1)
        outgoing = queue.Queue(maxsize=128)
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._socket, self._outgoing = sock, outgoing
        threading.Thread(target=self._receive, args=(sock, generation), daemon=True).start()
        threading.Thread(target=self._send, args=(sock, generation, outgoing), daemon=True).start()

    def request(self, command, data=None):
        with self._lock:
            if self._socket is None:
                raise ConnectionError("No server connection. Reconnect and retry explicitly.")
            request_id = self._next_id
            self._next_id += 1
            payload = json.dumps(
                {"type": command, "request_id": request_id, "data": data or {}},
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            if len(payload) > MAX_FRAME_BYTES:
                raise ValueError("Request exceeds the 1 MiB frame limit.")
            try:
                self._outgoing.put_nowait(payload + b"\n")
            except queue.Full:
                raise ConnectionError("Too many pending requests. Wait before retrying.") from None
        return request_id

    def close(self):
        with self._lock:
            sock, self._socket = self._socket, None
            self._generation += 1
            outgoing, self._outgoing = self._outgoing, None
        if outgoing is not None:
            try:
                outgoing.put_nowait(None)
            except queue.Full:
                pass
        self._close_socket(sock)

    @staticmethod
    def _close_socket(sock):
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def _disconnect(self, sock, generation, message):
        # Luồng đọc cũ có thể báo lỗi sau khi người dùng đã kết nối lại.
        with self._lock:
            if generation != self._generation or self._socket is not sock:
                return
            self._socket = None
            self._outgoing = None
        self._close_socket(sock)
        self.messages.put({"type": "DISCONNECTED", "message": message})

    def _current(self, sock, generation):
        with self._lock:
            return generation == self._generation and self._socket is sock

    def _send(self, sock, generation, outgoing):
        while self._current(sock, generation):
            try:
                payload = outgoing.get(timeout=0.25)
            except queue.Empty:
                continue
            if payload is None:
                return
            try:
                sock.sendall(payload)
            except OSError as exc:
                self._disconnect(
                    sock,
                    generation,
                    f"Server connection lost while sending: {exc}. Save is not confirmed.",
                )
                return

    def _receive(self, sock, generation):
        buffer = bytearray()
        try:
            while self._current(sock, generation):
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    continue
                if not chunk:
                    raise ConnectionError("Server connection closed. Pending changes are not confirmed.")
                buffer.extend(chunk)
                while True:
                    end = buffer.find(b"\n")
                    if end < 0:
                        if len(buffer) > MAX_FRAME_BYTES:
                            raise ValueError("Inbound frame exceeds the 1 MiB limit.")
                        break
                    if end > MAX_FRAME_BYTES:
                        raise ValueError("Inbound frame exceeds the 1 MiB limit.")
                    raw = bytes(buffer[:end])
                    del buffer[: end + 1]
                    message = json.loads(raw.decode("utf-8"))
                    if not isinstance(message, dict) or message.get("type") not in ("EVENT", "RESPONSE"):
                        raise ValueError("Expected a RESPONSE or EVENT object.")
                    if message["type"] == "RESPONSE" and (
                        type(message.get("request_id")) is not int or message["request_id"] <= 0
                    ):
                        raise ValueError("Response request_id must be a positive integer.")
                    if self._current(sock, generation):
                        self.messages.put(message)
        except (OSError, ValueError, UnicodeError) as exc:
            prefix = (
                "Protocol error"
                if isinstance(exc, (ValueError, UnicodeError))
                else "Server connection lost"
            )
            self._disconnect(sock, generation, f"{prefix}: {exc}")
