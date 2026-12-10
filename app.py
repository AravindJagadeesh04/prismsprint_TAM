"""Prism TAM Sizer - Streamlit UI.  Run:  streamlit run app.py"""
from __future__ import annotations

import os

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from tam import engine, report
from tam.ai import explain_input, get_provider, interpret_query, narrate
from tam.config import list_sectors
from tam.models import ASSUMPTION, KIND_BADGE

st.set_page_config(page_title="Prism TAM Sizer", page_icon="📐", layout="wide")

SECTORS = list_sectors()
provider = get_provider()


@st.cache_data(ttl=3600, show_spinner="Fetching source data…")
def load(sector_id: str, segment: str, mode: str):
    os.environ["TAM_DATA_MODE"] = mode
    return engine.resolve(sector_id, segment)


def money(v, r):
    return report.money(v, r.currency, r.fx)


# ------------------------------------------------------------------ sidebar: inputs
with st.sidebar:
    st.title("📐 Prism TAM Sizer")
    st.caption(f"AI: **{provider.label()}**")

    q = st.text_area("Ask a sizing question (optional)",
                     placeholder="e.g. What is the annual TAM for outsourced office cleaning in the USA in 2025?")
    if st.button("Interpret with AI", disabled=not q):
        st.session_state["interp"] = interpret_query(q, SECTORS, provider)
        it = st.session_state["interp"]
        if it.get("sector_id"):
            st.session_state["sector"] = it["sector_id"]
            if it.get("segment"):
                st.session_state["segment"] = it["segment"]
            if it.get("base_year"):
                st.session_state["base_year"] = int(it["base_year"])
    if it := st.session_state.get("interp"):
        with st.expander(f"Interpretation ({it.get('engine')}, confidence {it.get('confidence')})", expanded=True):
            st.json({k: it.get(k) for k in ("sector_id", "segment", "geography", "base_year", "is_service")})
            for n in it.get("notes", []):
                st.warning(n)
            if not it.get("sector_id"):
                st.error("No sector config matches. Add one in sectors/*.yaml (see sectors/_template.yaml).")

    st.divider()
    sector_id = st.selectbox("Service category", list(SECTORS), key="sector",
                             format_func=lambda s: f"{SECTORS[s]['name']} (NAICS {SECTORS[s].get('naics', '-')})")
    cfg = SECTORS[sector_id]
    st.text_input("Geography", cfg["geography"]["name"], disabled=True,
                  help="Each sector config is tied to one geography. Add a YAML file for others.")
    segs = cfg.get("segments", {})
    if st.session_state.get("segment") not in segs:
        st.session_state.pop("segment", None)
    segment = st.selectbox("Target customer segment", list(segs), key="segment",
                           format_func=lambda s: segs[s]["label"]) if segs else None
    st.session_state.setdefault("base_year", int(cfg.get("default_base_year", 2025)))
    base_year = st.number_input("Base year", 2018, 2035, key="base_year")
    currency = st.selectbox("Display currency", ["USD", "INR", "GBP", "JPY", "CAD", "AUD"],
                            help="Converted at the World Bank official annual-average rate (sourced).")
    mode = st.radio("Data mode", ["live", "offline"], horizontal=True,
                    help="live: call the public APIs (falls back to snapshot). offline: bundled snapshot only.")
    if st.button("↻ Refresh data"):
        load.clear()

res = load(sector_id, segment, mode)

# ------------------------------------------------------------------ assumption sliders
st.subheader(f"{cfg['name']} · {cfg['geography']['name']} · {int(base_year)}")
st.caption(cfg.get("description", ""))

ranged = [ri for ri in res.inputs.values() if ri.kind == ASSUMPTION or ri.has_range]
overrides = {}
with st.expander("🎛️ Adjust assumptions (TAM updates instantly)", expanded=True):
    cols = st.columns(min(len(ranged), 3) or 1)
    for i, ri in enumerate(ranged):
        with cols[i % len(cols)]:
            lo, hi = min(ri.low, ri.value), max(ri.high, ri.value)
            span = hi - lo
            step = float(span / 100) or 0.001
            v = st.slider(
                f"{KIND_BADGE[ri.kind].split()[0]} {ri.label}", float(lo - 0.5 * span), float(hi + 0.5 * span),
                float(ri.value), step=step, format="%.4f",
                key=f"sl_{sector_id}_{segment}_{ri.name}", help=ri.rationale)
            if abs(v - ri.value) > step / 2:  # ignore slider grid snapping; only real moves count as edits
                overrides[ri.name] = v

r = engine.compute(res, int(base_year), overrides, display_currency=currency)

# ------------------------------------------------------------------ headline
c1, c2, c3, c4 = st.columns(4)
c1.metric("Base TAM", money(r.base, r))
c2.metric("Low (P10)", money(r.low, r))
c3.metric("High (P90)", money(r.high, r))
c4.metric("Method gap", f"{r.gap_pct:.0%}" if r.gap_pct is not None else "n/a",
          help="How far apart the two methods are, as a share of their mean. Over 25% is flagged.")

nar = narrate(r, provider)
st.info(nar["text"] + f"\n\n_Summary: {nar['engine']}_" + (f" · {nar['note']}" if nar.get("note") else ""))

errors = [f for f in r.flags if f["level"] == "error"]
for f in errors:
    st.error(f["msg"])

tab_tri, tab_calc, tab_ledger, tab_sens, tab_flags, tab_export = st.tabs(
    ["📊 Triangulation", "🧮 Calculation", "📚 Sources & assumptions", "🌪️ Sensitivity", "🚩 Flags", "⬇️ Export"])

with tab_tri:
    fig = go.Figure()
    names = [m.label.split(" - ")[0] for m in r.methods.values()]
    k = r.fx["rate"] if r.fx else 1.0
    vals = [(m.value or 0) * k / 1e9 for m in r.methods.values()]
    err_lo = [((m.value or 0) - (m.p10 or 0)) * k / 1e9 for m in r.methods.values()]
    err_hi = [((m.p90 or 0) - (m.value or 0)) * k / 1e9 for m in r.methods.values()]
    fig.add_bar(x=names, y=vals, error_y=dict(type="data", symmetric=False, array=err_hi, arrayminus=err_lo),
                text=[money(m.value, r) for m in r.methods.values()], textposition="inside", insidetextanchor="middle",
                textfont=dict(color="white", size=16),
                marker_color=["#4C6EF5", "#12B886", "#FAB005"][: len(vals)])
    if r.base:
        fig.add_hline(y=r.base * k / 1e9, line_dash="dash", annotation_text=f"Base {money(r.base, r)}")
        fig.add_hrect(y0=r.low * k / 1e9, y1=r.high * k / 1e9, fillcolor="grey", opacity=0.1, line_width=0,
                      annotation_text="P10 to P90", annotation_position="top left")
    unit = (r.fx["currency"] if r.fx else r.currency) + " bn"
    fig.update_layout(yaxis_title=unit, height=420, margin=dict(t=30, b=10), showlegend=False)
    st.plotly_chart(fig, use_container_width=True)
    st.caption("Bars show each method's point estimate, and whiskers show its P10 to P90 range from Monte Carlo. "
               "Two independent methods that land close together make the estimate more defensible.")

with tab_calc:
    for m in r.methods.values():
        st.markdown(f"#### {m.label}")
        st.caption(m.explain)
        st.code(f"TAM = {m.formula}\n    = {m.substituted}\n    = {money(m.value, r)}", language="text")
    st.markdown(f"**Base TAM** = mean of methods = **{money(r.base, r)}** ({r.currency}, nominal, {int(base_year)}). "
                "**Range** = P10 to P90 of 20,000 Monte Carlo draws, using triangular distributions on every "
                "input that has a range (fixed seed, so reproducible).")
    if r.fx:
        st.caption(f"FX: {r.fx['rate']:.3f} {r.fx['currency']}/USD, World Bank official rate {r.fx['year']} "
                   f"([source]({r.fx['source_url']}), retrieved {r.fx['retrieved_at']}).")

with tab_ledger:
    rows = report.ledger_rows(r)
    df = pd.DataFrame(rows)[["type", "label", "value", "range", "source", "url", "retrieved", "origin", "proxy"]]
    st.dataframe(df, use_container_width=True, hide_index=True,
                 column_config={"url": st.column_config.LinkColumn("link", display_text="open ↗")})
    st.markdown("**🟢 Sourced** read directly from a public dataset · **🟡 Derived** computed in code from "
                "sourced data · **🔴 Assumption** analyst judgement with a range · **⚪ User input**")
    pick = st.selectbox("Inspect an input", list(r.inputs), format_func=lambda n: r.inputs[n].label)
    ri = r.inputs[pick]
    st.write({"value": report.fmt_value(ri), "calculation": ri.calc or "-", "rationale": ri.rationale or "-",
              "source": ri.source_url or "-", "retrieved": ri.retrieved_at or "-", "origin": ri.origin or "-"})
    if ri.kind == ASSUMPTION and st.button("🤖 Explain this assumption"):
        ex = explain_input(ri, cfg, provider)
        st.success(ex["text"] + f"\n\n_AI-generated explanation ({ex['engine']}). This is not a source._")

with tab_sens:
    mid = st.radio("Method", list(r.methods), horizontal=True, format_func=lambda m: r.methods[m].label.split(" - ")[0])
    m = r.methods[mid]
    if m.tornado:
        t = list(reversed(m.tornado))
        f2 = go.Figure()
        f2.add_bar(y=[x["label"] for x in t], x=[(x["tam_at_low"] - m.value) * k / 1e9 for x in t], orientation="h",
                   name="input at low", marker_color="#FA5252", base=m.value * k / 1e9)
        f2.add_bar(y=[x["label"] for x in t], x=[(x["tam_at_high"] - m.value) * k / 1e9 for x in t], orientation="h",
                   name="input at high", marker_color="#40C057", base=m.value * k / 1e9)
        f2.update_layout(barmode="overlay", height=120 + 50 * len(t), xaxis_title=unit, margin=dict(t=20))
        st.plotly_chart(f2, use_container_width=True)
        tdf = pd.DataFrame(m.tornado)[["label", "low_input", "high_input", "tam_at_low", "tam_at_high", "swing_pct"]]
        tdf["tam_at_low"] = tdf["tam_at_low"].map(lambda v: money(v, r))
        tdf["tam_at_high"] = tdf["tam_at_high"].map(lambda v: money(v, r))
        tdf["swing_pct"] = tdf["swing_pct"].map(lambda v: f"{v:.1%}")
        st.dataframe(tdf.rename(columns={"swing_pct": "swing (% of TAM)"}), hide_index=True, use_container_width=True)
    else:
        st.write("No ranged inputs for this method.")

with tab_flags:
    icon = {"error": "⛔", "warn": "⚠️", "info": "ℹ️", "ok": "✅"}
    for f in r.flags:
        st.write(f"{icon.get(f['level'], '•')} {f['msg']}")

with tab_export:
    html_doc = report.to_html(r, nar["text"])
    st.download_button("One-page summary (HTML, print to PDF)", html_doc, f"tam_{sector_id}_{int(base_year)}.html", "text/html")
    st.download_button("Audit trail (JSON)", report.to_json(r, nar["text"]), f"tam_{sector_id}_{int(base_year)}.json", "application/json")
    st.download_button("Input ledger (CSV)", report.to_csv(r), f"tam_{sector_id}_{int(base_year)}_ledger.csv", "text/csv")
    with st.expander("Preview summary"):
        st.components.v1.html(html_doc, height=900, scrolling=True)
