"""Start VERIX on this computer, without Docker:   python start.py

One window runs everything; closing it stops everything. An older VERIX that is still running can never answer the new page:
old copies are closed (Windows), every part gets a port nobody uses, and the browser opens only after the page has
reached the very server that was started here (it repeats VERIX_RUN_ID). Standard library only.
"""

import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND, FRONTEND = ROOT / "backend", ROOT / "frontend"
WINDOWS = os.name == "nt"
_OLD = re.compile(
    r"-m uvicorn (?:app\.main|ocr_service\.server):create_app|verix.*[\\/]node_modules[\\/].*vite(?:\.js)?\b", re.IGNORECASE)


def is_old_verix(command: str) -> bool:
    """A command line that runs a part of VERIX, from any folder. Nothing else is ever closed."""
    return bool(_OLD.search(command))


def close_old() -> None:
    listing = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"],
        capture_output=True, encoding="utf-8", errors="replace", timeout=60).stdout
    for process in json.loads(listing or "[]"):
        if process["ProcessId"] != os.getpid() and is_old_verix(process["CommandLine"] or ""):
            print("Closing an older VERIX that was still running.")
            try:
                os.kill(process["ProcessId"], signal.SIGTERM)
            except OSError:
                pass  # it ended by itself, or it belongs to someone else: then its port is simply not used


def settings(file: Path) -> dict[str, str]:
    """The lines NAME=value of backend/.env (see .env.example). Nothing in it is a command, and a wrong line is only skipped."""
    if not file.is_file():
        return {}
    lines = (line.strip().partition("=") for line in file.read_text(encoding="utf-8-sig").splitlines())
    return {name.strip(): value.strip().strip("'\"") for name, sign, value in lines if sign and re.fullmatch(r"[A-Z][A-Z0-9_]*", name.strip()) and value.strip()}


def free_port(wanted: int) -> int:
    """The first port from `wanted` on that nobody uses, on either address of "localhost"."""
    for port in range(wanted, wanted + 200):
        if any(_connects(host, port) for host in ("127.0.0.1", "::1")):
            continue
        try:
            with socket.socket() as s:
                if not WINDOWS:  # there it would allow a port that is in use; here it allows one that was just closed
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
    raise SystemExit("No free port was found. Restart the computer and try again.")


def _connects(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def answers(url: str, run: str, seconds: float, part: subprocess.Popen | None = None) -> bool:
    """Whether the server behind `url` is the one of this start. Gives up at once when `part` has ended."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # a company proxy has no part in this
    end = time.monotonic() + seconds
    while time.monotonic() < end and (part is None or part.poll() is None):
        try:
            if json.load(opener.open(url, timeout=5)).get("run") == run:
                return True
        except (OSError, ValueError):
            pass
        time.sleep(0.3)
    return False


def once(marker: Path, files: list[Path], work: Callable[[], bool]) -> bool:
    """Do `work` when `files` changed since it last succeeded."""
    wanted = hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()
    if marker.exists() and marker.read_text() == wanted:
        return True
    if not work():
        return False
    marker.write_text(wanted)
    return True


def _run(*command: object, cwd: Path) -> bool:
    return subprocess.run([str(c) for c in command], cwd=cwd).returncode == 0


def python_of(folder: Path, requirements: Path) -> Path | None:
    """The Python of a private folder with the packages of `requirements`; None when they could not be installed."""
    python = folder / ("Scripts/python.exe" if WINDOWS else "bin/python")

    def install() -> bool:
        print(f"Installing the packages of {folder.name} (only when they change)...")
        return (python.exists() or _run(sys.executable, "-m", "venv", folder, cwd=BACKEND)) and _run(
            python, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", requirements, cwd=BACKEND)

    return python if once(folder / "verix-installed", [requirements], install) else None


def main() -> int:
    for folder in (r"C:\Program Files\Tesseract-OCR", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR")):
        os.environ["PATH"] += os.pathsep + folder
    node, npm = shutil.which("node"), shutil.which("npm")
    for found, name in ((shutil.which("tesseract"), "Tesseract"), (node and npm, "Node.js")):
        if not found:
            print(f"{name} is not installed. VERIX needs it.")
            return 1
    if WINDOWS:
        try:
            close_old()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass  # not essential: a port in use is not chosen anyway

    python = python_of(BACKEND / ".venv", BACKEND / "requirements.txt")
    if python is None:
        print("The backend packages could not be installed. Check the internet connection and start again.")
        return 1
    ocr_python = python_of(BACKEND / ".venv-ocr", BACKEND / "ocr_service" / "requirements-rapid.txt")
    if not (BACKEND / "models" / "minilm" / "model.onnx").exists():
        _run(python, "scripts/fetch_model.py", cwd=BACKEND)  # without it VERIX compares words
    (FRONTEND / "node_modules").mkdir(exist_ok=True)
    if not once(FRONTEND / "node_modules" / "verix-installed", [FRONTEND / "package.json"], lambda: _run(npm, "install", "--no-audit", "--no-fund", cwd=FRONTEND)):
        print("The web page packages could not be installed. Check the internet connection and start again.")
        return 1

    run, token = secrets.token_hex(8), secrets.token_urlsafe(24)
    ocr, api, web = free_port(7860), free_port(8000), free_port(5173)
    uvicorn = ("-m", "uvicorn", "--factory", "--log-level", "warning", "--port")
    parts: dict[str, subprocess.Popen] = {}
    env = {**settings(BACKEND / ".env"), **os.environ, "VERIX_RUN_ID": run, "PYTHONUTF8": "1"}
    model = BACKEND / "models" / "diffnet.onnx"
    if model.exists():
        env.setdefault("VERIX_TAMPER_MODEL", str(model))
    if not env.get("VERIX_TAMPER_MODEL"):
        print("The AI model for edited photos is not installed (README, \"The AI model\"). Everything else works.")
    env.setdefault("VERIX_UPLOADS_PER_10MIN", "200")
    env.setdefault("VERIX_UPLOADS_PER_IP_10MIN", "400")
    if ocr_python:
        parts["RapidOCR"] = subprocess.Popen([ocr_python, *uvicorn, str(ocr), "ocr_service.server:create_app"], cwd=BACKEND,
                                             env={**env, "OCR_ENGINE": "rapid", "OCR_SERVICE_TOKEN": token})
        env |= {"VERIX_OCR_SERVICE_URL": f"http://127.0.0.1:{ocr}", "VERIX_OCR_SERVICE_TOKEN": token, "VERIX_OCR_SERVICE_TIMEOUT": "60"}
    else:
        print("RapidOCR could not be installed: Tesseract reads the invoices alone.")
    try:
        print("Starting VERIX...")
        parts["backend"] = subprocess.Popen([python, *uvicorn, str(api), "app.main:create_app"], cwd=BACKEND, env=env)
        if not answers(f"http://127.0.0.1:{api}/api/health", run, seconds=120, part=parts["backend"]):
            print("The backend did not start. The messages above say why.")
            return 1
        parts["web page"] = subprocess.Popen([node, "node_modules/vite/bin/vite.js", "--port", str(web), "--strictPort", "--logLevel", "warn"],
                                             cwd=FRONTEND, env={**env, "VERIX_API": f"http://127.0.0.1:{api}"})
        page = f"http://localhost:{web}"
        if env.get("VERIX_GOOGLE_CLIENT_ID") and env.get("VERIX_PUBLIC_URL", "").rstrip("/") != page:
            print(f"Sign-in will not work: VERIX_PUBLIC_URL is not {page}, the address of this start.")
        # asked through the page, so this proves the whole way: page -> proxy -> the server of this start
        if not answers(f"{page}/api/health", run, seconds=60, part=parts["web page"]):
            print("The web page did not start. The messages above say why.")
            return 1
        print(f"\nVERIX is ready: {page}\nKeep this window open. Close it to stop VERIX.\n")
        if "--no-browser" not in sys.argv:
            webbrowser.open(page)
        while all(parts[name].poll() is None for name in ("backend", "web page")):
            time.sleep(1)
        print("A part of VERIX stopped. Start it again.")
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for part in parts.values():
            part.terminate()


if __name__ == "__main__":
    sys.exit(main())
