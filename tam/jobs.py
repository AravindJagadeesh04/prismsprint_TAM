"""Tiny in-memory background jobs so the UI can show real progress for slow research."""
from __future__ import annotations

import threading
import time
import uuid
from typing import Callable

_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()


def start(fn: Callable[[], dict]) -> str:
    from .ai.research import PROGRESS
    jid = uuid.uuid4().hex[:12]
    job = {"status": "running", "pct": 2, "text": "Starting", "result": None, "t": time.time()}
    with _LOCK:
        for k in [k for k, v in _JOBS.items() if time.time() - v["t"] > 1800]:
            del _JOBS[k]
        _JOBS[jid] = job

    def upd(pct: int, text: str) -> None:
        job["pct"], job["text"] = max(job["pct"], min(98, pct)), text

    def run() -> None:
        PROGRESS.set(upd)
        try:
            job["result"] = fn()
        except Exception as e:                      # surfaced to the UI as an error result
            job["result"] = {"status": "error", "message": f"{type(e).__name__}: {e}"}
        job["pct"], job["text"], job["status"] = 100, "Done", "done"

    threading.Thread(target=run, daemon=True).start()
    return jid


def get(jid: str) -> dict | None:
    return _JOBS.get(jid)
