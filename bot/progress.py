"""Live progress of the current job (weekly batch, single post, publish), shown in the app."""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime

from . import paths

log = logging.getLogger("bot.progress")


class Progress:
    def __init__(self, kind: str, title: str):
        self.data = {
            "running": True, "kind": kind, "title": title,
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "finished_at": None, "ok": None, "result": "", "steps": [], "pid": os.getpid(),
        }
        self._save()

    def step(self, msg: str, level: str = "info") -> None:
        log.info("[%s] %s", self.data["kind"], msg)
        self.data["steps"].append({"t": datetime.now().strftime("%H:%M:%S"), "msg": msg, "level": level})
        self.data["steps"] = self.data["steps"][-80:]
        self._save()

    def done(self, ok: bool, result: str) -> None:
        self.data.update({"running": False, "ok": ok, "result": result,
                          "finished_at": datetime.now().isoformat(timespec="seconds")})
        self.step(result, "ok" if ok else "error")

    def _save(self) -> None:
        try:
            paths.DATA.mkdir(parents=True, exist_ok=True)
            tmp = paths.PROGRESS_FILE.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, paths.PROGRESS_FILE)
        except OSError:
            pass


class NullProgress(Progress):
    def __init__(self, *a, **k):  # noqa: D401 - prints only to the log
        self.data = {"steps": []}

    def _save(self) -> None:
        pass


def read() -> dict:
    try:
        d = json.loads(paths.PROGRESS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {"running": False, "steps": []}
    # a crashed or closed run would look "running" forever
    if d.get("running"):
        from .appctl import pid_alive
        try:
            age = time.time() - datetime.fromisoformat(d["started_at"]).timestamp()
            if age > 7200 or (d.get("pid") and age > 5 and not pid_alive(int(d["pid"]))):
                d["running"] = False
                d["ok"] = False
                d["result"] = "Stopped: the app was closed or restarted while this was running. Start it again."
        except (KeyError, ValueError, TypeError):
            pass
    return d
