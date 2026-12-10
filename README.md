# 📐 Prism TAM Sizer

Estimates the **Total Addressable Market** for a service industry and geography. Every number comes with
its source link, retrieval date and type (🟢 sourced · 🟡 derived · 🔴 assumption). The arithmetic is plain
Python and reproducible. AI helps interpret the question, explain assumptions and read source text, and every
AI output passes a code check before it is used.

**Demo:** outsourced janitorial / commercial cleaning services, USA (NAICS 561720), sized two independent ways.

| | Formula | Main source |
|---|---|---|
| **Top-down** (supply side) | SAS industry revenue × (1+CAGR)^(years) × segment share × non-employer uplift | Census Service Annual Survey + Quarterly Services Survey (via FRED) |
| **Bottom-up** (demand side) | Floorspace × (1+growth)^(years) × outsourced share × spend per sq ft | EIA CBECS 2018 |

Base TAM = mean of the two methods. The range = P10 to P90 of a 20,000-draw Monte Carlo (seed 42, so
reproducible). A gap of more than 25% between the methods is flagged.

---

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                   # optional
streamlit run app.py                                   # http://localhost:8501
```

CLI (same engine, no UI):

```bash
python -m tam.cli list
python -m tam.cli run janitorial_us --segment business --base-year 2025 --set outsourced_share=0.7 --out out/
python -m tam.cli ask "What is the annual TAM for outsourced office cleaning in the USA in 2025?"
python -m tam.cli validate          # check all sector YAMLs
python -m tam.cli refresh-snapshot  # pull live data into data/snapshot.json
pytest -q
```

## User guide (UI)

1. **Ask** (optional): type a question and click *Interpret with AI*. The tool fills in sector, segment and year,
   and flags questions it can't size (e.g. "tea *products*" are goods, not a service).
2. **Choose** the service category, target customer segment, base year and display currency (INR, GBP, … converted at
   the World Bank official rate, which is also sourced).
3. **Adjust** any 🔴 assumption or 🟡 derived input with the sliders. The TAM, range and charts update instantly.
4. Review the tabs:
   - **Triangulation**: both methods side by side with P10 to P90 whiskers
   - **Calculation**: each formula, then the same formula with the numbers filled in, then the result
   - **Sources & assumptions**: the full input ledger with links, retrieval dates and the rationale for each assumption
   - **Sensitivity**: a tornado chart of which input moves the TAM most
   - **Flags**: missing data, proxies, offline snapshot use, extrapolation distance, the gap between methods
5. **Export**: a one-page HTML summary (print it to PDF), a JSON audit trail, and a CSV of the inputs.

## Architecture

```
question ──► AI interpret (validated against the sector catalogue) ──► sector / segment / year
                                                                    │
sectors/*.yaml ──► resolve inputs ──► connectors: live API → cache → snapshot (never invents data)
                                    │
                                    ▼
                       ResolvedInput {value, kind, source_url, retrieved_at, calc, rationale, range}
                                    │
              engine.compute (pure Python): methods → Monte Carlo → tornado → flags
                                    │
          Streamlit UI  ·  CLI  ·  exports (HTML one-pager, JSON audit, CSV ledger)
```

| Path | What |
|---|---|
| `sectors/*.yaml` | **All sector logic**: inputs, sources, assumptions, segments, formulas. Add a sector = add a YAML file |
| `tam/connectors/` | Free data APIs: FRED CSV (no key), World Bank (no key), Census CBP (free key), static published tables |
| `tam/resolve.py` | Transforms: latest, CAGR, annualise, ratio over shared periods; records how each value was calculated |
| `tam/formula.py` | Safe formula evaluator (AST whitelist: + − × ÷ ** min max), no `eval` |
| `tam/engine.py` | Methods, triangulation, Monte Carlo, tornado, flags, FX |
| `tam/ai/` | LLM providers (none / Ollama / OpenAI-compatible) and four guarded AI tasks |
| `data/snapshot.json` | Offline copy of every source figure, with its URL and retrieval date |

## How AI is used (and kept honest)

No paid keys are needed. Set `TAM_LLM_PROVIDER` to `none` (rule-based), `ollama` (local model), or `openai`
(any OpenAI-compatible endpoint, e.g. LM Studio or an approved free tier).

| Task | Guardrail |
|---|---|
| Interpret the free-text question | The returned sector or segment must exist in the catalogue, the year must be plausible, otherwise the rules-based result is used |
| Extract a figure from a source page | The model must return a **verbatim quote**. Code checks the quote is really on the page and that the number appears in it |
| Explain an assumption | Labelled "AI-generated"; prompted not to state new statistics |
| Write the executive summary | **Number check**: any number not in the computed results gets the AI text rejected, and a template is used instead |

Local model: `ollama pull qwen2.5:7b-instruct`, then set `TAM_LLM_PROVIDER=ollama`.

## Data sources (all free and public)

| Source | Access | Used for |
|---|---|---|
| [FRED](https://fred.stlouisfed.org) CSV `fredgraph.csv?id=` | no key | Census SAS revenue by NAICS (`REVEF<naics>TAXABL`), QSS revenue by customer type |
| [World Bank API](https://api.worldbank.org/v2/) | no key | FX rates (`PA.NUS.FCRF`), GDP and population for other geographies |
| [Census API](https://api.census.gov) CBP | free key | Establishment counts / payroll by NAICS (bottom-up buyers) |
| [EIA CBECS 2018](https://www.eia.gov/consumption/commercial/) | published tables | Commercial floorspace (stored with the exact table row as evidence) |

## Deploy

- **Docker:** `docker build -t tam . && docker run -p 8501:8501 --env-file .env tam`
- **Streamlit Community Cloud** (free): point it at this repo and `app.py`. Set secrets as env vars.
- **CI** (`.github/workflows/ci.yml`): lint → validate YAMLs → tests (offline) → example output saved as a build artifact
  → check the app boots. A separate non-blocking job checks that the live APIs still respond in the expected format.

## Known limitations

- The customer-type split (QSS) exists only for NAICS sector 56, so it is used as a proxy for 561720 and flagged.
- CBECS 2018 floorspace is rolled forward 7 years using the 2012–2018 trend. Replace it with CBECS 2024 when published.
- `outsourced_share` and `spend_per_sqft` are assumptions with wide ranges, and they dominate the bottom-up method's uncertainty.
