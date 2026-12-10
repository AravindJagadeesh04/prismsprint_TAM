"""Prism TAM Sizer - web API + app + embeddable widget.   Run:  uvicorn api:app --port 8000

  /                 the web app (also usable inside an iframe: /?embed=1&sector=janitorial_us)
  /widget.js        one-line plugin: <script src="http://host/widget.js" data-sector="janitorial_us"></script>
  /api/*            JSON API (CORS open) for any other host: Excel add-in, browser extension, Teams tab, agents
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from tam import service
from tam.config import ConfigError
from tam.custom import CustomError

WEB = Path(__file__).parent / "web"
app = FastAPI(title="Prism TAM Sizer", version="0.2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class SizeReq(BaseModel):
    sector: str
    segment: Optional[str] = None
    base_year: Optional[int] = None
    currency: Optional[str] = None
    mode: Optional[str] = None                 # "live" | "offline"
    overrides: dict[str, float] = {}           # input name -> edited value
    custom: Optional[dict] = None              # manual industry definition (see tam/custom.py)


class AskReq(BaseModel):
    question: str


class ExplainReq(SizeReq):
    input: str


def _guard(fn, *a):
    try:
        return fn(*a)
    except (ConfigError, CustomError, KeyError, ValueError) as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/catalogue")
def catalogue():
    return service.catalogue()


@app.get("/api/industries")
def industries():
    return service.industries()


@app.post("/api/size")
def size(req: SizeReq):
    return _guard(service.size, req.model_dump())


@app.post("/api/interpret")
def interpret(req: AskReq):
    return service.interpret(req.question)


@app.post("/api/explain")
def explain(req: ExplainReq):
    return _guard(service.explain, req.model_dump(), req.input)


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
