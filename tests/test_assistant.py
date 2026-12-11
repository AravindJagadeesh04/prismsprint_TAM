import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tam.ai import assistant as A  # noqa: E402
from tam.ai.research import _defn  # noqa: E402


class RI:  # minimal stand-in for ResolvedInput
    name = "annual_spend"


def test_methodology_covers_the_core_topics():
    for k in ("Triangulation", "Monte Carlo", "20,000", "SAM = TAM", "SOM = SAM", "EXTERNAL spend", "PROVIDERS"):
        assert k in A.METHODOLOGY


def test_retrieval_answers_core_questions_instantly_and_correctly():
    r = A.answer("How is the range calculated?")
    assert "20,000" in r["text"] and r["sources"] == ["Range (Monte Carlo)"]
    assert "25%" in A.answer("what is triangulation")["text"]
    assert "ramp-up" in A.answer("what does the ramp-up mean?")["text"]


def test_unknown_and_market_figure_questions_do_not_guess():
    assert "won't guess" in A.answer("hello")["text"]
    m = A.answer("What is the market size of cleaning in India?")
    assert "AI research" in m["text"] and m["sources"] == []


def test_answers_use_the_users_own_estimate():
    from tam import service
    res = service.size({"sector": "janitorial_us", "mode": "offline", "_skip_narrative": True})
    assert res["tam"]["display"]["base"] in A.answer("What is my TAM?", [], res)["text"]
    assert "differ by" in A.answer("Why are my two methods different?", [], res)["text"]
    assert "SOM is" in A.answer("Why is my SOM smaller than my SAM?", [], res)["text"]


def test_chat_endpoint_needs_no_ai_provider():
    from fastapi.testclient import TestClient
    import api
    r = TestClient(api.app).post("/api/chat", json={"question": "How is the range calculated?", "history": []})
    assert r.status_code == 200 and "20,000" in r.json()["text"]


def test_research_prompt_carries_definition_and_customer_context():
    d = _defn(RI(), "mid-size hospitals; <script>")
    assert "EXTERNAL" in d and "mid-size hospitals" in d and "<" not in d


def test_every_curated_question_maps_to_its_section():
    from tam import service
    res = service.size({"sector": "janitorial_us", "mode": "offline", "_skip_narrative": True})
    assert len(A.faq(False)) == 14 and len(A.faq(True)) == 18
    for q, needs, target, _ in A.FAQ:
        r = A.answer(q, [], res)
        assert r["sources"] == [target] and "won't guess" not in r["text"], q


def test_free_chat_falls_back_to_local_search_when_gemini_is_down(monkeypatch):
    monkeypatch.setattr(A, "_gemini", lambda s, u: (_ for _ in ()).throw(A.LLMUnavailable("down")))
    r = A.answer_free("How is the range calculated?", [], None)
    assert "unavailable" in r["text"] and "20,000" in r["text"]


def test_free_chat_flags_unbacked_numbers(monkeypatch):
    monkeypatch.setattr(A, "_gemini", lambda s, u: "The market is 4.2bn in India.")
    assert "unverified" in A.answer_free("market?", [], None)["text"]
