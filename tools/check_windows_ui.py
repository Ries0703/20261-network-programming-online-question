"""Exercise the native client on Windows against an isolated Linux C server."""

import ctypes as ct
import socket
import struct
import subprocess
import sys
import time
import unittest
import uuid
import zlib
from ctypes import wintypes as wt
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import test_gui_clicks  # noqa: E402
import test_room_ui  # noqa: E402

out = ROOT / "build" / "windows-ui"
out.mkdir(parents=True, exist_ok=True)
user = ct.windll.user32
gdi = ct.windll.gdi32
user.SetProcessDPIAware()
for method in (
    user.GetAncestor,
    user.GetWindowDC,
    gdi.CreateCompatibleDC,
    gdi.CreateCompatibleBitmap,
    gdi.SelectObject,
):
    method.restype = ct.c_void_p


def capture(widget, name):
    # Print only this window, never the rest of the desktop.
    widget.lift()
    widget.update()
    ptr = ct.c_void_p
    hwnd = ptr(user.GetAncestor(ptr(widget.winfo_id()), 2))
    rect = wt.RECT()
    user.GetWindowRect(hwnd, ct.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    dc = ptr(user.GetWindowDC(hwnd))
    mem = ptr(gdi.CreateCompatibleDC(dc))
    bitmap = ptr(gdi.CreateCompatibleBitmap(dc, w, h))
    old = ptr(gdi.SelectObject(mem, bitmap))
    try:
        assert user.PrintWindow(hwnd, mem, 2)
        gdi.SelectObject(mem, old)
        header = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        pixels = ct.create_string_buffer(w * h * 4)
        assert gdi.GetDIBits(mem, bitmap, 0, h, pixels, header, 0) == h

        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

        rgb = bytearray(w * h * 3)
        for i in range(3):
            rgb[i::3] = pixels.raw[2 - i :: 4]
        rows = b"".join(b"\0" + rgb[j : j + w * 3] for j in range(0, len(rgb), w * 3))
        image = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b"")
        )
        (out / (name + ".png")).write_bytes(image)
    finally:
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(mem)
        user.ReleaseDC(hwnd, dc)


class IsolatedServer:
    def setUp(self):
        name = "testing-ui-" + uuid.uuid4().hex[:10]
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-d",
                "--name",
                name,
                "-p",
                "127.0.0.1::5051",
                "--mount",
                f"type=bind,source={ROOT},target=/app,readonly",
                "-w",
                "/app",
                "online-testing-app-dev",
                "sh",
                "-ec",
                "UI_PASS=Demo123! python3 tools/generate_demo_data.py --db /tmp/ui.sqlite3 --fixtures-only --students 2 --teachers 2 --questions 24 --password-env UI_PASS && exec ./build/testing-server --db /tmp/ui.sqlite3 --port 5051",
            ],
            check=True,
        )
        self.addCleanup(subprocess.run, ["docker", "stop", name], check=True)
        self.port = int(
            subprocess.check_output(["docker", "port", name, "5051/tcp"], text=True)
            .strip()
            .rsplit(":", 1)[-1]
        )
        for _ in range(50):
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.3) as sock:
                    sock.sendall(b'{"type":"PING","request_id":1,"data":{}}\n')
                    if b"pong" in sock.recv(4096):
                        break
            except OSError:
                pass
            time.sleep(0.2)
        else:
            self.fail("Test server did not answer PING")
        self.setup_windows()


class NativeWindows(IsolatedServer, test_room_ui.RoomClicks):
    def snapshot(self, widget, name):
        super().snapshot(widget, name)
        capture(widget, name)


class WindowsWorkflows(IsolatedServer, test_gui_clicks.GuiClickTests):
    def setup_windows(self):
        self.apps = []
        self.errors = []
        self.addCleanup(self.close_windows)

    def click(self, widget, x=None, y=None):
        top = widget.winfo_toplevel()
        top.geometry("+10+10")
        top.attributes("-topmost", True)
        top.update()
        try:
            # Win32 may still be stacking the previous dialog after lift().
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                top.lift()
                top.update()
                px = widget.winfo_rootx() + (widget.winfo_width() // 2 if x is None else x)
                py = widget.winfo_rooty() + (widget.winfo_height() // 2 if y is None else y)
                if widget.winfo_containing(px, py) == widget:
                    break
                time.sleep(0.05)
            super().click(widget, x, y)
        finally:
            if top.winfo_exists():
                top.attributes("-topmost", False)

    def button(self, parent, label):
        super().button(parent, label)
        if parent.winfo_exists() and label in (
            "Refresh history",
            "Refresh statistics",
            "Refresh homework",
            "Refresh classes",
            "Refresh rooms",
        ):
            capture(parent.winfo_toplevel(), label.replace(" ", "-"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
