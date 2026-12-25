"""Keeps exactly ONE copy of the app running, starts it quietly in the background, replaces old copies,
and restarts it after an update.

Why this exists: on Windows, two Python servers can share the same port. An older copy left running in
the background answered the page with old data, so the page hung on "Loading...". Now every start checks
who is answering on the port, and old copies are closed first.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib import error, request

from . import paths

log = logging.getLogger("bot.appctl")

APP_ID = "linkedin-ghostwriter"
APP_TASK_NAME = "LinkedIn Ghostwriter App"
QUIET_MARK = paths.DATA / ".quiet_start"  # "started by the watchdog, don't open the browser"

_NO_WINDOW = 0x08000000
_DETACHED = 0x00000008
_NEW_GROUP = 0x00000200
_BREAKAWAY = 0x01000000
_opener = request.build_opener(request.ProxyHandler({}))  # never send localhost through a proxy


# ---------------------------------------------------------------- code version (detects updates)


def _code_files() -> list[Path]:
    pkg = Path(__file__).resolve().parent
    files = sorted(pkg.glob("*.py")) + [pkg / "web" / "index.html", paths.ROOT / "main.py"]
    return [f for f in files if f.exists()]


def code_stamp() -> tuple:
    """Cheap fingerprint (sizes + times) used to notice that files changed."""
    out = []
    for f in _code_files():
        try:
            st = f.stat()
            out.append((f.name, st.st_size, st.st_mtime_ns))
        except OSError:
            pass
    return tuple(out)


def code_version() -> str:
    """Fingerprint of the code itself. Two processes with the same value run the same version."""
    h = hashlib.sha1()
    for f in _code_files():
        try:
            h.update(f.name.encode())
            h.update(f.read_bytes().replace(b"\r\n", b"\n"))
        except OSError:
            pass
    return h.hexdigest()[:12]


# ---------------------------------------------------------------- talking to a running app


def port_of(cfg: dict) -> int:
    return int((cfg.get("app") or {}).get("port", 8787))


def ping(port: int, timeout: float = 4.0) -> dict | None:
    """What is answering on the port?
    {"code": ...}   this app (current style)
    {"old": True}   something answers but has no /api/ping - an older copy of this app
    None            nothing answers
    """
    url = f"http://127.0.0.1:{port}/api/ping"
    try:
        with _opener.open(request.Request(url), timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8") or "{}")
        return data if data.get("app") == APP_ID else {"old": True}
    except error.HTTPError as e:
        return {"old": True, "status": e.code}
    except (error.URLError, OSError, ValueError):
        return None


def post(port: int, path: str, body: dict | None = None, timeout: float = 8.0) -> dict:
    req = request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body or {}).encode(),
                          headers={"Content-Type": "application/json", "X-Ghostwriter": "1"}, method="POST")
    with _opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def wait_for(port: int, code: str | None = None, timeout: float = 45.0) -> dict | None:
    """Wait until the app answers (and, if code is given, runs that version)."""
    end = time.time() + timeout
    while time.time() < end:
        info = ping(port, timeout=3)
        if info and not info.get("old") and (code is None or info.get("code") == code):
            return info
        time.sleep(1.0)
    return None


def wait_free(port: int, timeout: float = 10.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if ping(port, timeout=2) is None:
            return True
        time.sleep(0.5)
    return False


# ---------------------------------------------------------------- processes


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5  # access denied = it exists
        code = wintypes.DWORD()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _run(args: list[str], timeout: int = 30) -> str:
    try:
        p = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout,
                           creationflags=_NO_WINDOW if os.name == "nt" else 0)
        return p.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def listening_pids(port: int) -> set[int]:
    pids: set[int] = set()
    if os.name == "nt":
        for line in _run(["netstat", "-ano", "-p", "TCP"]).splitlines():
            parts = line.split()
            # listening sockets have no remote end (0.0.0.0:0) - works in every Windows language
            if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[1].endswith(f":{port}") and parts[2] in ("0.0.0.0:0", "[::]:0"):
                try:
                    pids.add(int(parts[-1]))
                except ValueError:
                    pass
    else:
        for x in _run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"]).split():
            try:
                pids.add(int(x))
            except ValueError:
                pass
    pids.discard(0)
    return pids


def _cmdline(pid: int) -> tuple[str, str]:
    """(process name, command line)"""
    if os.name == "nt":
        out = _run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                    f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}'; if ($p) {{ $p.Name; $p.CommandLine }}"])
        lines = out.splitlines() + ["", ""]
        return lines[0].strip(), lines[1].strip()
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
    except OSError:
        raw = _run(["ps", "-o", "args=", "-p", str(pid)]).strip()
    return (raw.split(" ")[0].rsplit("/", 1)[-1] if raw else ""), raw


def is_our_app(pid: int) -> bool:
    name, cmd = _cmdline(pid)
    return name.lower().startswith("python") and "main.py" in cmd


def kill(pid: int) -> None:
    if os.name == "nt":
        _run(["taskkill", "/PID", str(pid), "/T", "/F"])
    else:
        import signal
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def stop_old_copies(port: int) -> int:
    """Close every older copy of this app that is listening on the port. Returns how many."""
    victims = [p for p in listening_pids(port) if p != os.getpid() and is_our_app(p)]
    for p in victims:
        log.warning("Closing an older copy of the app (process %s)", p)
        kill(p)
    if victims:
        wait_free(port, 10)
    return len(victims)


def pythonw() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def start_background(quiet: bool = True, port: int | None = None) -> str:
    """Start the app with no window. quiet=True: don't open the browser."""
    if quiet:
        try:
            QUIET_MARK.parent.mkdir(parents=True, exist_ok=True)
            QUIET_MARK.write_text(str(time.time()), encoding="utf-8")
        except OSError:
            pass
    if os.name == "nt":
        # Prefer the Windows task: it restarts the app if it ever crashes
        try:
            out = subprocess.run(["schtasks", "/Run", "/TN", APP_TASK_NAME], capture_output=True, text=True,
                                 errors="replace", creationflags=_NO_WINDOW, timeout=30)
            if out.returncode == 0 and (port is None or wait_for(port, None, 20)):
                return "task"
        except (OSError, subprocess.SubprocessError):
            pass
        if port is not None and ping(port, timeout=2):
            return "task"
    args = [pythonw(), str(paths.ROOT / "main.py"), "app", "--no-browser"]
    kw = dict(cwd=str(paths.ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if os.name == "nt":
        last: OSError | None = None
        for flags in (_DETACHED | _NEW_GROUP | _BREAKAWAY, _DETACHED | _NEW_GROUP):
            try:
                subprocess.Popen(args, creationflags=flags, **kw)
                return "process"
            except OSError as e:  # breakaway not allowed inside some jobs - try without it
                last = e
        raise RuntimeError(f"Could not start the app: {last}")
    subprocess.Popen(args, start_new_session=True, **kw)
    return "process"


def quiet_start_requested() -> bool:
    """True (once) if the watchdog started this copy - then no browser tab pops up."""
    try:
        ts = float(QUIET_MARK.read_text(encoding="utf-8").strip() or 0)
        QUIET_MARK.unlink()
        return time.time() - ts < 300
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------- the watchdog (runs with every 10-minute check)


def watchdog(cfg: dict) -> str | None:
    """Make sure the current version of the app is running. Called by `main.py tick`."""
    if not (cfg.get("app") or {}).get("autostart", True):
        return None
    from . import store  # local import: store imports nothing from here
    port = port_of(cfg)
    mine = code_version()
    info = ping(port)
    if info is None:
        if listening_pids(port):  # something holds the port but doesn't answer (stuck copy)
            if store.lock_busy():
                return None
            stop_old_copies(port)
        how = start_background(quiet=True, port=port)
        ok = wait_for(port, None, 45)
        msg = f"The app was not running - started it ({how})." + ("" if ok else " It has not answered yet.")
        log.info(msg)
        return msg
    if info.get("old"):
        if store.lock_busy():
            return None  # a post or batch is in progress - replace it at the next check
        n = stop_old_copies(port)
        how = start_background(quiet=True, port=port)
        ok = wait_for(port, mine, 45)
        msg = f"Replaced {n} older copy(ies) of the app with the current version ({how})." + ("" if ok else " Not answering yet.")
        log.warning(msg)
        return msg
    # A current-style copy restarts itself when its files change; nothing to do.
    return None
