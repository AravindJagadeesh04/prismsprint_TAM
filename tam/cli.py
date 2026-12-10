"""Command line: reproducible runs without the UI.

  python -m tam.cli list
  python -m tam.cli run janitorial_us --segment business --base-year 2025 --set outsourced_share=0.7 --out out/
  python -m tam.cli ask "What is the annual TAM for outsourced office cleaning in the USA in 2025?"
  python -m tam.cli refresh-snapshot      # pull live data into data/snapshot.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import engine, report
from .ai import interpret_query, narrate
from .config import list_sectors, validate


def _overrides(pairs):
    out = {}
    for p in pairs or []:
        k, v = p.split("=", 1)
        out[k.strip()] = float(v)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tam")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("sector")
    r.add_argument("--segment")
    r.add_argument("--base-year", type=int)
    r.add_argument("--currency")
    r.add_argument("--set", action="append", help="override an input, e.g. outsourced_share=0.7")
    r.add_argument("--out", help="folder for summary.html / audit.json / ledger.csv")
    a = sub.add_parser("ask")
    a.add_argument("question")
    sub.add_parser("validate")
    sub.add_parser("refresh-snapshot")
    args = ap.parse_args(argv)

    if args.cmd == "list":
        for sid, c in list_sectors().items():
            print(f"{sid:24s} {c['name']} [{c['geography']['code']}] segments={list(c.get('segments', {}))}")
    elif args.cmd == "validate":
        bad = {sid: validate(c) for sid, c in list_sectors().items()}
        for sid, errs in bad.items():
            print(sid, "OK" if not errs else errs)
        sys.exit(1 if any(bad.values()) else 0)
    elif args.cmd == "ask":
        print(json.dumps(interpret_query(args.question, list_sectors()), indent=2))
    elif args.cmd == "run":
        res = engine.run(args.sector, args.segment, args.base_year, _overrides(args.set), args.currency)
        text = narrate(res)["text"]
        print(text)
        for m in res.methods.values():
            print(f"  {m.id:10s} {report.money(m.value, res.currency)}   = {m.substituted}")
        for f in res.flags:
            print(f"  [{f['level']}] {f['msg']}")
        if args.out:
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "summary.html").write_text(report.to_html(res, text))
            (out / "audit.json").write_text(report.to_json(res, text))
            (out / "ledger.csv").write_text(report.to_csv(res))
            print(f"wrote {out}/summary.html, audit.json, ledger.csv")
    elif args.cmd == "refresh-snapshot":
        from .connectors.base import SNAPSHOT_PATH, load_snapshot, series_to_dict
        from .connectors.sources import REGISTRY
        snap = load_snapshot()
        for key in list(snap):
            if key.startswith("_") or key.startswith("static:"):
                continue
            parts = key.split(":")
            conn = REGISTRY[parts[0]]
            params = {"series": parts[1]} if parts[0] == "fred" else {"country": parts[1], "indicator": parts[2]}
            try:
                s = conn.fetch_live(**params)
                snap[key] = {**snap[key], **series_to_dict(s)}
                print("refreshed", key)
            except Exception as e:
                print("kept old", key, e)
        SNAPSHOT_PATH.write_text(json.dumps(snap, indent=2))


if __name__ == "__main__":
    main()
