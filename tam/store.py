"""Saved estimates: one human-readable JSON file per analysis (plus its HTML report) in ./saved.

Plain files, not a database, so they are easy to open, back up, copy or share (and safe inside OneDrive).
Override the folder with TAM_SAVE_DIR.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

SAVE_DIR = Path(os.environ.get("TAM_SAVE_DIR") or Path(__file__).resolve().parent.parent / "saved")
_ID = re.compile(r"^[A-Za-z0-9_-]{6,40}$")


class StoreError(ValueError):
    pass


def _path(sid: str, ext: str = "json") -> Path:
    if not _ID.match(sid or ""):
        raise StoreError("bad id")
    return SAVE_DIR / f"{sid}.{ext}"


def _write(p: Path, text: str) -> None:
    SAVE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)                              # atomic: a crash never leaves a half-written file


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(rec: dict, report_html: str | None = None) -> dict:
    sid = rec.get("id") or uuid.uuid4().hex[:12]
    old = load(sid) if rec.get("id") and _path(sid).exists() else None
    rec = {**rec, "id": sid, "created": (old or {}).get("created") or now(), "updated": now()}
    _write(_path(sid), json.dumps(rec, indent=2, ensure_ascii=False))
    if report_html:
        _write(_path(sid, "html"), report_html)
    return meta(rec)


def load(sid: str) -> dict:
    p = _path(sid)
    if not p.exists():
        raise KeyError(sid)
    return json.loads(p.read_text(encoding="utf-8"))


def delete(sid: str) -> None:
    for ext in ("json", "html"):
        p = _path(sid, ext)
        if p.exists():
            p.unlink()


def meta(rec: dict) -> dict:
    s = rec.get("summary") or {}
    return {"id": rec["id"], "title": rec.get("title", "Untitled"), "created": rec.get("created"), "updated": rec.get("updated"),
            "mode": rec.get("mode"), "tam": s.get("tam"), "sam": s.get("sam"), "som": s.get("som"),
            "edited": len(rec.get("overrides") or {}), "researched": len(rec.get("findings") or {})}


def list_all() -> list[dict]:
    if not SAVE_DIR.exists():
        return []
    out = []
    for p in SAVE_DIR.glob("*.json"):
        try:
            out.append(meta(json.loads(p.read_text(encoding="utf-8"))))
        except Exception:
            continue                                # skip files that are not ours / are damaged
    return sorted(out, key=lambda m: m.get("updated") or "", reverse=True)


def report_path(sid: str) -> Path:
    p = _path(sid, "html")
    if not p.exists():
        raise KeyError(sid)
    return p
