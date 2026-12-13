"""Compose readiness checks the actual application protocol, not just an open port."""

import json
import socket

with socket.create_connection(("127.0.0.1", 5051), timeout=2) as connection:
    connection.settimeout(2)
    frame = json.dumps({"type": "PING", "request_id": 1, "data": {}}).encode() + b"\n"
    connection.sendall(frame)
    with connection.makefile("rb") as stream:
        reply = json.loads(stream.readline(8192))
    if reply.get("ok") is not True or reply.get("data", {}).get("pong") is not True:
        raise SystemExit(1)
