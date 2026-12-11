"""Prism TAM Sizer - web API + app + embeddable widget.   Run:  uvicorn api:app --port 8000

  /                 the web app (also usable inside an iframe: /?embed=1&sector=janitorial_us)
  /widget.js        one-line plugin: <script src="http://host/widget.js" data-sector="janitorial_us"></script>
  /api/*            JSON API (CORS open) for any other host: Excel add-in, browser extension, Teams tab, agents
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from tam import jobs, service, store
from tam.config import ConfigError
from tam.custom import CustomError

WEB = Path(__file__).parent / "web"
_env = Path(__file__).parent / ".env"          # tiny .env loader (real environment variables win)
if _env.exists():
    for _l in _env.read_text(encoding="utf-8-sig").splitlines():
        if "=" in _l and not _l.lstrip().startswith("#"):
            _k, _v = _l.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"'))
app = FastAPI(title="Prism TAM Sizer", version="0.2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class SizeReq(BaseModel):
    sector: str
    segment: Optional[str] = None
    base_year: Optional[int] = None
    currency: Optional[str] = None
    mode: Optional[str] = None                 # "live" | "offline"
    overrides: dict[str, float] = {}           # input name -> edited value
    approach: Optional[str] = None             # "both" (default) | "top_down" | "bottom_up"
    narrative: bool = False                    # the written summary uses a slow local LLM; the app does not show it, so it is off unless asked for
    custom: Optional[dict] = None              # manual industry definition (see tam/custom.py)


class AskReq(BaseModel):
    question: str


class ExplainReq(SizeReq):
    input: str
    context: str = ""                          # e.g. the user's own definition of their target customers


class ChatReq(SizeReq):
    question: str
    history: list[dict] = []
    sector: Optional[str] = None
    mode: str = "faq"                          # "faq" = instant local search; "free" = Gemini (after the FAQ is used up)


def _guard(fn, *a):
    try:
        return fn(*a)
    except (ConfigError, CustomError, KeyError, ValueError, store.StoreError) as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/catalogue")
def catalogue():
    return service.catalogue()


@app.get("/api/industries")
def industries():
    return service.industries()


@app.post("/api/size")
def size(req: SizeReq):
    return _guard(service.size, {**req.model_dump(), "_skip_narrative": not req.narrative})


@app.post("/api/interpret")
def interpret(req: AskReq):
    return service.interpret(req.question)


@app.post("/api/explain")
def explain(req: ExplainReq):
    return _guard(service.explain, req.model_dump(), req.input)


@app.post("/api/research")
def research(req: ExplainReq):
    return _guard(service.research, req.model_dump(), req.input, req.context[:400])


@app.post("/api/research/start")
def research_start(req: ExplainReq):
    body, name, ctx = req.model_dump(), req.input, req.context[:400]
    _guard(service.size, {**body, "_skip_narrative": True})        # fail fast on a bad request
    return {"job": jobs.start(lambda: service.research(body, name, ctx))}


@app.get("/api/research/{jid}")
def research_status(jid: str):
    j = jobs.get(jid)
    if not j:
        raise HTTPException(404, "unknown job")
    return {"status": j["status"], "pct": j["pct"], "text": j["text"], "result": j["result"]}


class SaveReq(BaseModel):
    id: Optional[str] = None
    title: Optional[str] = None
    mode: Optional[str] = None
    scope: dict = {}                           # the UI's scope choices, so the analysis can be reopened exactly
    request: dict                              # the /api/size request that produced the result
    findings: dict = {}                        # AI research figures the user applied (quote, source, date)
    context: str = ""


@app.post("/api/saves")
def save_estimate(req: SaveReq):
    return _guard(service.save_estimate, req.model_dump())


@app.get("/api/saves")
def list_saves():
    return store.list_all()


@app.get("/api/saves/{sid}")
def get_save(sid: str):
    try:
        return store.load(sid)
    except (KeyError, store.StoreError):
        raise HTTPException(404, "not found")


@app.get("/api/saves/{sid}/report")
def get_report(sid: str):
    try:
        return FileResponse(store.report_path(sid), media_type="text/html")
    except (KeyError, store.StoreError):
        raise HTTPException(404, "not found")


@app.delete("/api/saves/{sid}")
def delete_save(sid: str):
    try:
        store.delete(sid)
    except store.StoreError:
        raise HTTPException(404, "not found")
    return {"ok": True}


@app.get("/api/faq")
def faq(has_estimate: bool = False):
    from tam.ai.assistant import faq as _faq
    return _faq(has_estimate)


@app.post("/api/chat")
def chat(req: ChatReq):
    return _guard(service.chat, req.model_dump(), req.question[:1000], req.history, req.mode)


@app.post("/api/export/{fmt}")
def export(fmt: str, req: SizeReq):
    body, mime = _guard(service.export, req.model_dump(), fmt)
    return Response(body, media_type=mime, headers={"Content-Disposition": f'attachment; filename="tam_{req.sector}.{fmt}"'})


@app.post("/api/refresh")
def refresh():
    service.refresh()
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/", StaticFiles(directory=WEB), name="web")
