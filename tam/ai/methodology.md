# Prism TAM Sizer: methodology (the only source the assistant may use for "how we do it")

## What the tool does
It estimates the Total Addressable Market (TAM) for a service industry in a geography, sizes it two independent ways,
and narrows it to SAM and SOM. Every number carries its source link, retrieval date and a type badge. The arithmetic is plain,
reproducible Python. AI never does the arithmetic.

## Definitions
- TAM (total addressable market): total annual spend on the service by all target customers in the geography, if every customer who could buy did buy from third-party providers. In-house work is excluded.
- SAM (serviceable available market): the part of the TAM you can actually serve given where you operate, which customer types your offer fits, which of their purchases your service lines cover, and which customers your channels can reach.
- SOM (serviceable obtainable market): the part of the SAM you can realistically win by your target year (usually year 3 to 5), given your win rate, how far you will have ramped up, and your delivery capacity.
- Industry revenue means revenue earned by the PROVIDERS of the service (what sellers take in), not the revenue of the customers' industries.
- Annual spend per customer means EXTERNAL spend only, paid to outside providers, excluding in-house cost. It is per buying customer, so it is not reduced a second time by the share that buys externally.
- "Share of revenue from target customers" and "Number of target customers" must use the same customer definition, otherwise the two methods will not triangulate.

## The two methods
1. Top-down (supply side): latest industry revenue, rolled forward to the base year at the industry's growth rate (CAGR), times the share earned from the chosen customer segment, times a small uplift for sole-proprietor providers not covered by the survey.
   Janitorial demo formula: industry_revenue x (1 + industry_cagr)^(base_year - revenue_year) x customer_share x nonemployer_uplift.
2. Bottom-up (demand side): the number of target customers (or floorspace), times the share that buys externally, times annual spend per buyer.
   Janitorial demo formula: floorspace x (1 + floorspace_growth)^(base_year - floorspace_year) x outsourced_share x spend_per_sqft.
Manual (user-entered) industries use: customers x adoption_share x annual_spend for bottom-up, and market_revenue x (1 + market_growth)^(base_year - revenue_year) x segment_share for top-down.

## Triangulation
Base TAM is the mean of the two methods. If they differ by more than 25% of their mean, a warning flag is raised: it means at least one input is off or the two methods define the market differently. Fix it by checking definitions first (see above), then the most sensitive inputs.

## Range (Monte Carlo)
Each uncertain input has a low, base and high value. The tool draws 20,000 random scenarios from a triangular distribution on each input and recomputes the TAM. Low = P10 and High = P90 of those runs, so 80% of runs fall between them. The random seed is fixed (42), so the same inputs always give the same range.

## Sensitivity (tornado)
Each input is moved alone from its low to its high value while the others stay at base. The size of the swing in the result ranks which inputs matter most. Research effort should go to the top of this list first.

## Input types (colour badges)
- Sourced (green): read directly from a public dataset, with link and date.
- Derived (yellow): calculated in code from sourced data; the calculation is shown.
- Assumption (red): analyst judgement, editable, always with a range and a rationale.
- User input (grey): entered by the user, labelled as such; never presented as sourced data.
A proxy is a sourced number that stands in for an unavailable direct measure; it is labelled "proxy".

## The funnel: TAM to SAM to SOM
<!-- kw: what is the formula from tam to sam to som how are sam and som calculated formula funnel steps -->
SAM = TAM x places you serve x customer fit x service-line coverage x channel reach.
SOM = SAM x win rate x ramp-up (share of the steady win rate reached by the target year) x delivery capacity.
These shares depend on the user's company, so no public source exists. They start as labelled placeholders (a flag stays on until the user edits them). Ranges for SAM and SOM come from the same Monte Carlo.
- places you serve: share of demand in regions you can sell to and support today.
- customer fit: share of buyers whose size, industry and needs match your offer.
- service-line coverage: of what customers spend in this category, the part covered by the services you offer.
- channel reach: share of those customers your sales team, partners and distribution can reach.
- win rate: deals won divided by qualified opportunities.
- ramp-up: how far along you expect to be by the target year; new entrants rarely reach a steady win rate immediately.
- delivery capacity: share of won demand your team and operations can serve.

## Avoiding double counting
<!-- kw: how do i avoid double counting overlap twice shrink consistent definitions -->
- Use provider revenue, not customer revenue, for industry revenue: what sellers take in, not what the buyers' industries earn.
- Use EXTERNAL spend only for annual spend per customer: it is already per buying customer, so it must not be reduced again by the share that buys externally.
- Use the same customer definition for the customer count and for the share of revenue from target customers, otherwise the two methods will not triangulate.
- Funnel shares (places you serve, customer fit, service-line coverage, channel reach) should not overlap: each one removes a different slice of demand.

## If your industry is not listed
<!-- kw: what if my industry is not listed manual custom add not in list missing sector -->
Only some industries have a sourced data pack. For any other industry, choose "Not listed: add manually" and enter the inputs yourself: industry revenue (what providers earn), its year and growth, your customers' share, the number of target customers, the share that buys externally and their annual spend. Each is labelled user-entered with a range, never presented as sourced data. The same engine, Monte Carlo and sensitivity then run on them. You can use AI research to find figures to enter.

## Data sources
- Census Service Annual Survey (SAS) and Quarterly Services Survey (QSS), read through FRED (no key): industry revenue by NAICS and revenue by customer type.
- EIA CBECS 2018: commercial floorspace (published tables, stored with the exact table row as evidence).
- World Bank API: FX rates, GDP and population for other geographies.
- Census County Business Patterns (free key): establishment counts.
- Data order: live API, then local cache, then the bundled offline snapshot. The tool never invents data.
- Industries come from the 2022 NAICS list (96 subsectors). Only some have a sourced data pack; for any other industry the user enters inputs manually and they are labelled user-entered.
- The QSS reports revenue by customer type only for NAICS sector 56 overall, so the janitorial business-share is a sector-level proxy.

## Flags the tool can raise
Methods differ by more than 25%; data rolled forward more than 3 years; SAM/SOM still on placeholders; inputs coming from the offline snapshot; number of analyst-assumption inputs; missing FX rate; calculation errors or missing inputs.

## How AI is used, and how it is kept honest
- Interpreting a free-text question: the sector or segment returned must exist in the catalogue, otherwise a rules-based result is used.
- AI research for one input: the AI proposes a figure plus a verbatim quote from a web page. Code then re-reads the page and checks that the quote is on it and contains the number. Anything that fails is dropped. The user decides whether to apply each verified figure.
- Explaining an assumption: labelled "AI-generated"; not a source.
- Executive summary: any number not in the computed results gets the text rejected and a template used instead.
- This assistant is a search over this methodology and the current estimate (no AI model). It returns the matching text as written and never produces new market statistics.

## How to use it
<!-- kw: how do i use start steps walkthrough guide get started -->
Triangulate: pick an industry and subset, set scope (geography, customer segment, year, currency), review each method input (value, source, date, slider), set the SAM and SOM shares, then read the estimate page (TAM, P10 to P90, both methods, funnel, calculation, sources, sensitivity, flags, export to HTML, JSON or CSV).
AI research: the assistant asks a few questions one at a time, can research chosen inputs online with quote verification, and asks for the SAM/SOM shares only you can know.
