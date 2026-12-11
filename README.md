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
uvicorn api:app --port 8000                            # web app: http://localhost:8000  (API docs: /docs)
```

CLI (same engine, no UI): `python -m tam.cli run janitorial_us --set outsourced_share=0.7 --out out/`,
`python -m tam.cli ask "..."`, `validate`, `refresh-snapshot`; tests: `pytest -q`.

## Use it as a web app *or* a plugin

One backend, one static page, three ways to use it:

| Mode | How |
|---|---|
| **Web app** | Open `http://host:8000/` |
| **Embeddable plugin** | Paste on any page (intranet, Notion embed, CMS, Teams tab): `<script src="http://host:8000/widget.js" data-sector="janitorial_us" data-segment="business" data-year="2025"></script>` |
| **API for other hosts** | `POST /api/size {sector, segment, base_year, currency, overrides:{outsourced_share:0.7}}` returns the full result (TAM, range, methods, ledger, sensitivity, flags). CORS is open, so an Excel add-in, browser-extension side panel or agent tool can call it. Also `/api/catalogue`, `/api/interpret`, `/api/explain`, `/api/export/{html,json,csv}` |

## User guide (UI)

1. **Land** on two buttons: *Triangulate* or *AI research*.
2. **Triangulate** opens a step-by-step popup. Pick an industry (96 NAICS 2022 subsectors, A to Z), then a subset (its 6-digit industries, A to Z), then details. After the details comes an **Approach** step (both methods, top-down only or bottom-up only; choose based on the information you have available). Both fields are type-to-search (everyday words such as *aviation* work too; arrow keys and Enter supported), and each choice moves focus to the next field (`data/naics_2022.json`, U.S. Census Bureau). Subsets with a sourced data pack are tagged. For anything not listed, choose *Not listed: add manually* and enter the inputs yourself (each is labelled as user-entered). Then: scope, then each method as a short story. Every input is a step showing its value, its source link and date (or the rationale and range for assumptions), with a slider for anything adjustable. A running estimate sits at the bottom.
3. **Funnel:** after the two TAM methods, two short chapters narrow the market. **SAM** = TAM × places you serve × customer fit × service-line coverage × channel reach. **SOM** = SAM × win rate × ramp-up × delivery capacity. The starting shares are labelled placeholders (a flag stays on until you edit them), and the SAM and SOM ranges come from the same Monte Carlo.
4. **Estimate** page: base TAM, P10 to P90 range, both methods side by side, the TAM → SAM → SOM funnel, plus Calculation, Sources, Sensitivity and Flags. The Sensitivity section has what-if tables (each input −20% to +20%, plus a two-way grid for the top two inputs). **Export PDF** (beside the title) prints the whole page to PDF; every estimate is also autosaved. *Edit assumptions* reopens the popup.
5. **AI research** is a chat that asks one question at a time, from the industry onwards: industry, subset, geography, customer segment, year, currency and approach (plus each figure for a manual industry), then who your target customers are, then every input of your approach (research online, keep, or enter your own value, with a progress bar while sources are read), then the SAM/SOM shares only you know. **Try AI instead** on the estimate page opens the same chat for the market already sized, skipping the setup questions. Every researched figure shows its quote, source link and date, and code has confirmed the quote is on the page. Type a question at any time and the assistant answers it.
6. **Methodology assistant** (robot-head icon, bottom-right, in Triangulate and on the estimate page). It first offers 14 common questions (18 once you have an estimate) as buttons; each answer is an instant local lookup in `tam/ai/methodology.md` plus chunks built from your current estimate, with no AI call, so it cannot invent facts. A "✎ Ask my own question" button (and the end of the list) opens a text box for your own questions; those go to Gemini, which is told to answer only from the methodology and your numbers, and any figure it cannot back is flagged. Typed questions inside the AI-research chat use the local lookup only. Edit `methodology.md` (and `FAQ` / the synonym list in `tam/ai/assistant.py`) to change what it knows.

## Excel and PowerPoint add-in

The same app runs as an Office task pane (Excel and PowerPoint, desktop or web). Office only loads task panes over **HTTPS**, so the add-in uses a second server on `https://localhost:8443`; the normal `http://localhost:8000` keeps working for the browser.

One-time setup (the certificate step installs a trusted local certificate, so you run it yourself):

```powershell
npx office-addin-dev-certs install              # accept the Windows prompt; makes https://localhost trusted
.\addin\start-addin.ps1                         # starts https://localhost:8443 (leave it running)
npx office-addin-dev-settings sideload addin\manifest.xml   # registers the add-in with desktop Office
```

Restart Excel or PowerPoint, then **Home > Open TAM Sizer** (or Insert > My Add-ins > Developer Add-ins). On Office for the web: Insert > Add-ins > Upload My Add-in > `addin/manifest.xml`. Remove it later with `npx office-addin-dev-certs uninstall` and `npx office-addin-dev-settings unregister addin\manifest.xml`.

Inside the pane the results page gets an **Insert into Excel** or **Insert into PowerPoint** button: Excel gets a new sheet (summary, methods, every input with its source and date, AI-researched figures with quotes, flags, and a chart); PowerPoint gets a new summary slide. Estimates still auto-save. Browser pop-ups (alert/confirm/prompt) are not allowed in Office panes, so the app uses its own dialogs. `addin/manifest.xml` points at `https://localhost:8443`; to publish it for others, host the app on a real HTTPS domain and change every `localhost:8443` in the manifest (and keep the same `<Id>`).

## Saved estimates

Every estimate you reach is **saved automatically** (and again whenever you edit it) as a readable file in `saved/`: `<id>.json` holds your choices, edits, the AI-research figures you applied (with quote, source link and date) and the result summary, and `<id>.html` is the offline report. Open **Saved estimates** on the home page or the results page to reopen, rename, view the report or delete one. Reopening restores your exact inputs. Embedded widgets (`?embed=1`) never write to disk. Set `TAM_SAVE_DIR` to store the files elsewhere. `saved/` is gitignored: it is your data.

## Architecture

```
question ──► AI interpret (validated against the sector catalogue)
sectors/*.yaml ──► resolve inputs ──► connectors: live API → cache → snapshot (never invents data)
                         ResolvedInput {value, kind, source_url, retrieved_at, calc, rationale, range}
                         engine.compute (pure Python): methods → Monte Carlo → tornado → flags
                         tam/service.py  (JSON in / JSON out)
                    ┌────────────┼─────────────┐
                 api.py (FastAPI)           tam/cli.py
        web/index.html · web/widget.js
```


| Path | What |
|---|---|
| `sectors/*.yaml` | **All sector logic**: inputs, sources, assumptions, segments, formulas. Add a sector = add a YAML file |
| `tam/connectors/` | Free data APIs: FRED CSV (no key), World Bank (no key), Census CBP (free key), static published tables |
| `tam/resolve.py` | Transforms: latest, CAGR, annualise, ratio over shared periods; records how each value was calculated |
| `tam/formula.py` | Safe formula evaluator (AST whitelist: + − × ÷ ** min max), no `eval` |
| `tam/engine.py` | Methods, triangulation, Monte Carlo, tornado, flags, FX |
| `tam/service.py`, `api.py`, `web/` | JSON service, HTTP API, and the single-page UI + embeddable widget |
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

Gemini (optional, `GEMINI_API_KEY` in `.env`) powers AI research (the methodology assistant does not use it); it falls back through several Gemini models, then the local model. Google Search grounding needs a billed key; on a free key, research reads pages Gemini suggests and rejects anything that fails the quote check.

## Data sources (all free and public)

| Source | Access | Used for |
|---|---|---|
| [FRED](https://fred.stlouisfed.org) CSV `fredgraph.csv?id=` | no key | Census SAS revenue by NAICS (`REVEF<naics>TAXABL`), QSS revenue by customer type |
| [World Bank API](https://api.worldbank.org/v2/) | no key | FX rates (`PA.NUS.FCRF`), GDP and population for other geographies |
| [Census API](https://api.census.gov) CBP | free key | Establishment counts / payroll by NAICS (bottom-up buyers) |
| [EIA CBECS 2018](https://www.eia.gov/consumption/commercial/) | published tables | Commercial floorspace (stored with the exact table row as evidence) |

## Deploy

- **Docker:** `docker build -t tam . && docker run -p 8000:8000 --env-file .env tam`
- Any free Python host (Render, Fly, Azure App Service): start command `uvicorn api:app --host 0.0.0.0 --port $PORT`.
- **CI** (`.github/workflows/ci.yml`): lint → validate YAMLs → tests (offline) → example output saved as a build artifact
  → check the API boots. A separate non-blocking job checks that the live APIs still respond in the expected format.

## Known limitations

- The customer-type split (QSS) exists only for NAICS sector 56, so it is used as a proxy for 561720 and flagged.
- CBECS 2018 floorspace is rolled forward 7 years using the 2012–2018 trend. Replace it with CBECS 2024 when published.
- `outsourced_share` and `spend_per_sqft` are assumptions with wide ranges, and they dominate the bottom-up method's uncertainty.
