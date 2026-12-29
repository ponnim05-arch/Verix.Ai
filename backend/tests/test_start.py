"""start.py: the page must reach the server that was just started, never an older VERIX that is still running."""

import json
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import start  # noqa: E402

from app.main import create_app  # noqa: E402


@pytest.fixture
def old_server():
    """An older VERIX: healthy, but not the one that was just started."""

    class Handler(BaseHTTPRequestHandler):
        body = {"status": "ok"}

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(self.body).encode())

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server, Handler
    server.shutdown()


def test_a_port_that_is_in_use_is_never_chosen(old_server):
    taken = old_server[0].server_port
    port = start.free_port(taken)
    assert port != taken
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))


def test_a_port_that_was_just_closed_is_used_again():
    """The browser keeps the AI key per address: VERIX must not move to another port without a reason."""
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as uvicorn and Vite do
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        client = socket.create_connection(("127.0.0.1", port))
        server.accept()[0].close()  # the server's side closes first: its port now waits a minute
        client.close()
    assert start.free_port(port) == port


def test_only_the_server_that_was_just_started_is_accepted(old_server):
    server, handler = old_server
    url = f"http://127.0.0.1:{server.server_port}/api/health"
    assert start.answers(url, "run-2", seconds=0.5) is False  # it is healthy, and it is the wrong one
    handler.body = {"status": "ok", "run": "run-2"}
    assert start.answers(url, "run-2", seconds=5) is True


def test_a_part_that_ended_is_not_waited_for():
    ended = subprocess.Popen([sys.executable, "-c", ""])
    ended.wait()
    began = time.monotonic()
    assert start.answers("http://127.0.0.1:1/", "x", seconds=30, part=ended) is False and time.monotonic() - began < 5


def test_the_server_says_which_start_it_belongs_to(tmp_path, monkeypatch):
    def health():
        return TestClient(create_app(data_dir=tmp_path)).get("/api/health").json()

    monkeypatch.delenv("VERIX_RUN_ID", raising=False)
    assert health() == {"status": "ok"}
    monkeypatch.setenv("VERIX_RUN_ID", "run-3")
    assert health() == {"status": "ok", "run": "run-3"}


@pytest.mark.parametrize("command, ours", [
    (r'C:\V\backend\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --port 8000', True),
    (r'cmd /k .venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --port 8000', True),
    (r'python -m uvicorn ocr_service.server:create_app --factory --port 7860', True),
    (r'"node" "C:\Users\me\Downloads\Verix.Ai-business-insights\frontend\node_modules\.bin\\..\vite\bin\vite.js"', True),
    (r'node C:\work\other-shop\node_modules\vite\bin\vite.js', False),  # another project of the person
    (r'python -m uvicorn main:app --port 8000', False),
    (r'"C:\Program Files\Code\Code.exe" C:\Verix.Ai\frontend\vite.config.ts', False),
    (r'C:\Verix.Ai\backend\.venv\Scripts\python.exe start.py', False), ("", False),
])
def test_only_old_copies_of_verix_are_closed(command, ours):
    assert start.is_old_verix(command) is ours


def test_packages_are_installed_once_and_again_when_the_list_changes(tmp_path):
    listed, marker = tmp_path / "requirements.txt", tmp_path / "marker"
    listed.write_text("a")
    ran = []
    install = lambda ok: start.once(marker, [listed], lambda: ran.append(1) or ok)  # noqa: E731
    assert install(False) is False and install(True) is True and install(True) is True
    assert len(ran) == 2  # the failed one is tried again, the finished one is not
    listed.write_text("b")
    assert install(True) and len(ran) == 3


def test_the_settings_file_is_read_as_plain_names_and_values(tmp_path):
    file = tmp_path / ".env"
    assert start.settings(file) == {}
    file.write_text('\ufeff# a note\nVERIX_PUBLIC_URL=http://localhost:5173\n# VERIX_RULES=date\nEMPTY=\n GST = "a=b" \nrm -rf x\nlower=1\n', encoding="utf-8")
    assert start.settings(file) == {"VERIX_PUBLIC_URL": "http://localhost:5173", "GST": "a=b"}
