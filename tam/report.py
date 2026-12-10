"""Exports: one-page HTML summary (print to PDF from the browser), JSON audit file, CSV ledger."""
from __future__ import annotations

import csv
import html
import io
import json
from datetime import datetime

from .models import KIND_BADGE


def money(v, cur="USD", fx=None):
    if v is None:
        return "n/a"
    if fx:
        v, cur = v * fx["rate"], fx["currency"]
    if cur == "INR":  # Indian convention: 1 lakh crore = 1e12, 1 crore = 1e7
        return f"INR {v / 1e12:,.2f} lakh crore" if abs(v) >= 1e12 else f"INR {v / 1e7:,.0f} crore"
    return f"{cur} {v / 1e9:,.1f}bn" if abs(v) >= 1e9 else f"{cur} {v / 1e6:,.1f}m"


def fmt_value(ri) -> str:
    if ri.value is None:
        return "MISSING"
    u = ri.unit
    if u in ("share",):
        return f"{ri.value:.1%}"
    if u == "%/yr":
        return f"{ri.value:.2%}/yr"
    if u == "year":
        return str(int(ri.value))
    if u in ("USD", "sq ft") and abs(ri.value) >= 1e6:
        return f"{ri.value / 1e9:,.2f}bn {u}"
    return f"{ri.value:,.4g} {u}".strip()


def ledger_rows(r) -> list[dict]:
    rows = []
    for ri in r.inputs.values():
        rows.append({
            "input": ri.name, "label": ri.label, "type": KIND_BADGE.get(ri.kind, ri.kind), "value": fmt_value(ri),
            "range": f"{ri.low:,.4g} to {ri.high:,.4g}" if ri.has_range else "",
            "source": ri.source_title, "url": ri.source_url, "retrieved": ri.retrieved_at,
            "origin": ri.origin, "calculation": ri.calc, "rationale": ri.rationale, "proxy": "yes" if ri.proxy else "",
        })
    return rows


def to_json(r, narrative: str = "") -> str:
    return json.dumps({
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "sector": r.sector["id"], "segment": r.segment, "geography": r.sector["geography"]["code"],
        "base_year": r.base_year, "currency": r.currency,
        "tam": {"base": r.base, "p10": r.low, "p90": r.high, "method_gap_pct": r.gap_pct},
        "funnel": r.funnel,
        "methods": {m.id: {"formula": m.formula, "substituted": m.substituted, "value": m.value,
                           "p10": m.p10, "p90": m.p90, "tornado": m.tornado} for m in r.methods.values()},
        "inputs": ledger_rows(r), "flags": r.flags, "fx": r.fx, "narrative": narrative,
    }, indent=2, default=str)


def to_csv(r) -> str:
    rows = ledger_rows(r)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def to_html(r, narrative: str = "") -> str:
    e = html.escape
    cur, fx = r.currency, r.fx
    seg_label = (r.sector.get("segments", {}).get(r.segment, {}) or {}).get("label", r.segment or "All")
    meth_rows = "".join(
        f"<tr><td>{e(m.label)}</td><td class=n>{money(m.value, cur, fx)}</td>"
        f"<td class=n>{money(m.p10, cur, fx)} to {money(m.p90, cur, fx)}</td>"
        f"<td><code>{e(m.substituted)}</code></td></tr>" for m in r.methods.values())
    def src_cell(x):
        cell = f'<a href="{e(x["url"])}">{e(x["source"][:60])}</a>' if x["url"] else e(x["rationale"][:300])
        return cell + (" (proxy)" if x["proxy"] else "")

    led = "".join(
        f"<tr><td>{e(x['label'])}</td><td>{e(x['type'])}</td><td class=n>{e(x['value'])}</td>"
        f"<td>{e(x['range'])}</td><td>{src_cell(x)}</td><td>{e(x['retrieved'])}</td></tr>" for x in ledger_rows(r))
    flags = "".join(f"<li class={f['level']}>{e(f['msg'])}</li>" for f in r.flags if f["level"] != "info")
    tor = sorted((t for m in r.methods.values() for t in m.tornado), key=lambda t: -t["swing"])[:4]
    tor_rows = "".join(f"<tr><td>{e(t['label'])}</td><td class=n>{money(t['tam_at_low'], cur, fx)}</td>"
                       f"<td class=n>{money(t['tam_at_high'], cur, fx)}</td></tr>" for t in tor)
    fx_note = (f"<p class=small>Converted at {fx['rate']:.2f} {fx['currency']}/USD (World Bank official rate, "
               f"{fx['year']}; <a href='{e(fx['source_url'])}'>source</a>).</p>") if fx else ""
    fu = r.funnel
    funnel_html = "" if not fu else (
        "<h2>Market funnel</h2><table><tr><th>Stage</th><th>Value</th><th>P10 to P90</th><th>Share of TAM</th></tr>"
        f"<tr><td>TAM</td><td class=n>{money(r.base, cur, fx)}</td><td class=n>{money(r.low, cur, fx)} to {money(r.high, cur, fx)}</td><td class=n>100%</td></tr>"
        f"<tr><td>SAM (serviceable)</td><td class=n>{money(fu['sam']['base'], cur, fx)}</td><td class=n>{money(fu['sam']['low'], cur, fx)} to {money(fu['sam']['high'], cur, fx)}</td><td class=n>{fu['sam_share']:.0%}</td></tr>"
        f"<tr><td>SOM (obtainable)</td><td class=n>{money(fu['som']['base'], cur, fx)}</td><td class=n>{money(fu['som']['low'], cur, fx)} to {money(fu['som']['high'], cur, fx)}</td><td class=n>{fu['som_share']:.1%}</td></tr></table>"
        "<p class=small>SAM and SOM shares are the user's own inputs (placeholders unless edited).</p>")
    return f"""<!doctype html><html><head><meta charset=utf-8><title>TAM - {e(r.sector['name'])}</title>
<style>body{{font:13px/1.45 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#1d1d1f;max-width:960px;margin:24px auto;padding:0 20px}}
h1{{font-size:20px;margin:0}}h2{{font-size:14px;margin:18px 0 6px;border-bottom:1px solid #ddd;padding-bottom:3px}}
.kpi{{display:flex;gap:28px;margin:14px 0}}.kpi div{{background:#f5f5f7;border-radius:8px;padding:10px 14px}}
.kpi b{{display:block;font-size:22px}}table{{border-collapse:collapse;width:100%;font-size:12px}}
td,th{{border-bottom:1px solid #eee;padding:4px 6px;text-align:left;vertical-align:top}}.n{{text-align:right;white-space:nowrap}}
code{{font-size:11px}}.small{{font-size:11px;color:#666}}li.warn{{color:#9a6700}}li.error{{color:#b42318}}
@media print{{body{{margin:0}}a{{color:inherit}}}}</style></head><body>
<h1>{e(r.sector['name'])} - {e(r.sector['geography']['name'])}, {r.base_year}</h1>
<div class=small>Segment: {e(seg_label)} · NAICS {e(str(r.sector.get('naics', '')))} · Currency: {fx['currency'] if fx else cur}, nominal · Generated {datetime.now():%Y-%m-%d %H:%M}</div>
<div class=kpi><div>Base TAM<b>{money(r.base, cur, fx)}</b></div><div>P10 to P90 range<b>{money(r.low, cur, fx)} to {money(r.high, cur, fx)}</b></div>
<div>Method gap<b>{f"{r.gap_pct:.0%}" if r.gap_pct is not None else "n/a"}</b></div></div>{fx_note}
<p>{e(narrative)}</p>
<h2>Methods (triangulated)</h2><table><tr><th>Method</th><th>Value</th><th>P10 to P90</th><th>Calculation</th></tr>{meth_rows}</table>
{funnel_html}<h2>Sensitivity (inputs that move the TAM most)</h2><table><tr><th>Input</th><th>TAM at low</th><th>TAM at high</th></tr>{tor_rows}</table>
<h2>Inputs &amp; provenance</h2><table><tr><th>Input</th><th>Type</th><th>Value</th><th>Range</th><th>Source / rationale</th><th>Retrieved</th></tr>{led}</table>
<h2>Flags &amp; data gaps</h2><ul>{flags or '<li>None</li>'}</ul>
<p class=small>Base = mean of methods; range = P10/P90 of a 20,000-draw Monte Carlo (triangular distributions on ranged inputs, seed 42).
All arithmetic is deterministic Python; AI is used only for interpretation and explanation. 🟢 sourced 🟡 derived 🔴 assumption.</p>
</body></html>"""
