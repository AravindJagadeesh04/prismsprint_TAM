"""AI guardrails tested with a stub model (no network, no keys)."""
import os

os.environ["TAM_DATA_MODE"] = "offline"

from tam import engine  # noqa: E402
from tam.ai.providers import Provider  # noqa: E402
from tam.ai.tasks import extract_figure, interpret_query, narrate  # noqa: E402
from tam.config import list_sectors  # noqa: E402


class Stub(Provider):
    available = True

    def __init__(self, reply):
        self.reply = reply

    def chat(self, system, user, json_mode=False):
        return self.reply

    def label(self):
        return "stub"


def test_interpret_rejects_invented_sector():
    out = interpret_query("office cleaning USA 2025", list_sectors(),
                          Stub('{"sector_id": "made_up_sector", "segment": "x", "base_year": 1999}'))
    assert out["sector_id"] == "janitorial_us"  # fell back to the rules match
    assert out["segment"] is None and out["base_year"] == 2025


def test_narrative_with_invented_number_is_rejected():
    r = engine.run("janitorial_us", "business", 2025)
    out = narrate(r, Stub("The market is worth USD 123.4bn and growing 9% a year."))
    assert out["engine"] == "template" and "rejected" in out["note"]


def test_extract_figure_verified_and_hallucination_caught():
    page = "In 2022, janitorial services revenue totalled $72,795 million according to the SAS."
    good = extract_figure(page, "revenue", Stub('{"value": 72795000000, "unit": "USD", "quote": "totalled $72,795 million"}'))
    assert good["verified"]
    bad = extract_figure(page, "revenue", Stub('{"value": 81000000000, "unit": "USD", "quote": "totalled $81 billion"}'))
    assert not bad["verified"]
