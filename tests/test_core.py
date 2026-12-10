import os

os.environ["TAM_DATA_MODE"] = "offline"  # tests never hit the network

import pytest  # noqa: E402

from tam import engine, report  # noqa: E402
from tam.ai.tasks import _rules_interpret, narrate, numbers_in, verify_extraction  # noqa: E402
from tam.config import list_sectors, validate  # noqa: E402
from tam.formula import FormulaError, evaluate, substitute  # noqa: E402


def test_all_sector_configs_valid():
    for sid, cfg in list_sectors().items():
        assert validate(cfg) == [], sid


def test_formula_is_safe_and_correct():
    assert evaluate("a * (1 + g) ** (y1 - y0)", {"a": 100, "g": 0.1, "y1": 2025, "y0": 2023}) == pytest.approx(121)
    with pytest.raises(FormulaError):
        evaluate("__import__('os').system('echo hi')", {})
    with pytest.raises(FormulaError):
        evaluate("a * b", {"a": 1, "b": None})
    assert substitute("floorspace * floorspace_growth", {"floorspace": 2.0, "floorspace_growth": 0.5}) == "2 * 0.5"


def test_janitorial_reproducible_hand_calc():
    r = engine.run("janitorial_us", "business", 2025)
    td = r.methods["top_down"]
    i = {k: v.value for k, v in r.inputs.items()}
    hand = i["industry_revenue"] * (1 + i["industry_cagr"]) ** (2025 - i["industry_revenue_year"]) \
        * i["customer_share"] * i["nonemployer_uplift"]
    assert td.value == pytest.approx(hand)
    # sourced snapshot values (FRED REVEF56172TAXABL 2022, 2018)
    assert i["industry_revenue"] == 72_795e6
    assert i["industry_cagr"] == pytest.approx((72795 / 55336) ** 0.25 - 1)
    assert r.low < r.base < r.high
    assert set(r.methods) == {"top_down", "bottom_up"}


def test_monte_carlo_is_deterministic():
    a = engine.run("janitorial_us", "business", 2025)
    b = engine.run("janitorial_us", "business", 2025)
    assert (a.low, a.high) == (b.low, b.high)


def test_overrides_change_tam_and_are_flagged():
    base = engine.run("janitorial_us", "business", 2025)
    up = engine.run("janitorial_us", "business", 2025, overrides={"spend_per_sqft": 2.0, "outsourced_share": 0.7})
    assert up.methods["bottom_up"].value == pytest.approx(base.methods["bottom_up"].value * (2.0 / 1.4) * (0.7 / 0.6))
    assert any("Edited by user" in f["msg"] for f in up.flags)


def test_every_non_assumption_input_has_provenance():
    r = engine.run("janitorial_us", "business_and_government", 2025)
    for ri in r.inputs.values():
        if ri.kind in ("sourced", "derived"):
            assert ri.source_url.startswith("https://") and ri.retrieved_at, ri.name
        if ri.kind == "assumption":
            assert ri.rationale and ri.has_range, ri.name


def test_tornado_ranks_assumptions():
    r = engine.run("janitorial_us", "business", 2025)
    tor = r.methods["bottom_up"].tornado
    assert tor[0]["swing"] >= tor[-1]["swing"]


def test_extraction_guard():
    page = "Total revenue for janitorial services was $72,795 million in 2022, up from 2021."
    ok = verify_extraction(page, "was $72,795 million in 2022", 72_795e6)
    assert ok["verified"]
    assert not verify_extraction(page, "was $80,000 million in 2022", 80_000e6)["verified"]  # fabricated quote
    assert not verify_extraction(page, "was $72,795 million in 2022", 90_000e6)["verified"]  # wrong number


def test_rules_interpreter_and_product_flag():
    s = list_sectors()
    out = _rules_interpret("TAM for commercial office cleaning services in the USA 2026", s)
    assert out["sector_id"] == "janitorial_us" and out["base_year"] == 2026 and out["geography"] == "US"
    tea = _rules_interpret("annual TAM for outsourced Tea products in USA", s)
    assert tea["is_service"] is False and tea["notes"]


def test_narrative_numbers_come_from_results():
    r = engine.run("janitorial_us", "business", 2025)
    text = narrate(r)["text"]
    allowed = set(numbers_in(str(__import__("tam.ai.tasks", fromlist=["x"]).facts_from_result(r))))
    assert all(any(abs(n - a) < 1e-6 * max(1, a) for a in allowed) for n in numbers_in(text))


def test_exports_render():
    r = engine.run("janitorial_us", "business", 2025, display_currency="INR")
    assert r.fx and r.fx["rate"] > 50
    assert "lakh crore" in report.to_html(r, "x")
    assert report.to_csv(r).startswith("input,")
    assert '"base"' in report.to_json(r)


def test_monte_carlo_reproducible_across_processes():
    """Set iteration order changes with PYTHONHASHSEED; the range must not."""
    import subprocess
    import sys
    code = "from tam import engine; print(engine.run('janitorial_us','business',2025).low)"
    outs = {subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           env={**os.environ, "PYTHONHASHSEED": str(seed), "TAM_DATA_MODE": "offline"}).stdout
            for seed in (0, 1, 2, 3)}
    assert len(outs) == 1, outs
