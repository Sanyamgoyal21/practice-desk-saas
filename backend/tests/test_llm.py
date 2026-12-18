"""Optional LLM writer (Sarvam). No network: httpx.post is replaced, so these run offline without a key."""
import httpx
import pytest

from app.config import get_settings
from app.retrieval import llm
from app.retrieval.answer import NOT_FOUND, Answer, Evidence

EXTRACTIVE = Answer("**14 calendar days** [1]", "answered",
                    [Evidence("d1", "agreement.pdf", 13, [0, 0, 1, 1], "must be received within 14 calendar days")], {})


@pytest.fixture
def sarvam(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "llm_provider", "sarvam")
    monkeypatch.setattr(s, "sarvam_api_key", "sk_test_not_real")
    monkeypatch.setattr(s, "llm_model", "")
    calls = []

    def respond(status=200, content="The deadline is **14 calendar days** [1].", finish="stop"):
        def fake_post(url, json, timeout, headers):
            calls.append({"url": url, "json": json, "headers": headers})
            body = {"choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": content}}]}
            if status != 200:
                body = {"error": {"code": "rate_limit_exceeded_error", "message": "slow down"}}
            return httpx.Response(status, json=body)
        monkeypatch.setattr(llm.httpx, "post", fake_post)
    return respond, calls


def test_sarvam_rewrites_with_valid_citations(sarvam):
    respond, calls = sarvam
    respond()
    out = llm.rewrite_with_llm("claim deadline?", EXTRACTIVE)
    assert out.text == "The deadline is **14 calendar days** [1]." and out.meta["writer"] == "llm:sarvam:sarvam-105b"
    req = calls[0]
    assert req["url"] == llm.SARVAM_URL and req["headers"]["api-subscription-key"] == "sk_test_not_real"
    assert req["json"]["model"] == "sarvam-105b" and req["json"]["messages"][0]["role"] == "system"
    assert "<evidence n=\"1\"" in req["json"]["messages"][1]["content"]  # evidence passed as delimited data


@pytest.mark.parametrize("kwargs", [
    {"content": "It is 30 days [7]."},          # cites evidence that was never supplied
    {"content": "It is 14 days."},              # no citation at all
    {"status": 429},                            # quota / rate limit
    {"finish": "length", "content": "The dead"},  # truncated
    {"content": ""},
])
def test_sarvam_ungrounded_or_failed_output_keeps_extractive(sarvam, kwargs):
    respond, _ = sarvam
    respond(**kwargs)
    assert llm.rewrite_with_llm("claim deadline?", EXTRACTIVE) is EXTRACTIVE


def test_sarvam_think_tags_stripped_and_not_found_respected(sarvam):
    respond, _ = sarvam
    respond(content="<think>hmm</think>" + NOT_FOUND)
    out = llm.rewrite_with_llm("CEO colour?", EXTRACTIVE)
    assert out.text == NOT_FOUND and out.status == "not_found"


def test_missing_key_or_no_evidence_skips_the_call(sarvam, monkeypatch):
    respond, calls = sarvam
    respond()
    assert llm.rewrite_with_llm("q", Answer(NOT_FOUND, "not_found", [], {})).text == NOT_FOUND
    monkeypatch.setattr(get_settings(), "sarvam_api_key", "")
    assert llm.rewrite_with_llm("q", EXTRACTIVE) is EXTRACTIVE
    assert calls == []


def test_writer_tag_changes_cache_key(sarvam, monkeypatch):
    assert llm.writer_tag() == "llm:sarvam:sarvam-105b"
    monkeypatch.setattr(get_settings(), "llm_provider", "extractive")
    assert llm.writer_tag() == "extractive"


@pytest.mark.parametrize("path", ["summary", "fields"])
def test_structured_answers_are_not_reworded(sarvam, path):
    """Field-by-field answers keep their exact wording, so reconciliation and review warnings cannot be dropped."""
    respond, calls = sarvam
    respond(content="Total is 3,250.00 [1].")
    ans = Answer("- Total: **3,250.00** [1]\n- Reconciliation: difference 10.00", "answered",
                 [Evidence("d1", "invoice.png", 1, [0, 0, 1, 1], "TOTAL 3,250.00")], {"path": path})
    assert llm.rewrite_with_llm("Summarise the invoice", ans) is ans and not calls
