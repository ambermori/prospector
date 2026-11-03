"""llm.py 的纯函数：拿 两份合成的 Responses API 响应当 fixture。"""
import json
from pathlib import Path

import pytest

from app import llm

FIX = Path(__file__).parent / "fixtures"


def _load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_parse_text_response_collects_sources_citations_and_searches():
    r = llm.parse_response(_load("resp_search_text.json"))
    assert "350" in r.text
    assert r.searches == 5  # tool_usage.web_search.num_requests，不是 web_search_call 的个数（2 个）
    assert len(r.sources) >= 20
    assert {c["url"] for c in r.citations} == {"https://www.example.org/", "https://www.example.org/mission"}
    assert r.input_tokens == 12408 and r.output_tokens == 192
    assert llm.normalize_url("https://example.org/mission/") in r.seen()


def test_parse_json_response_and_strip_inline_citations():
    r = llm.parse_response(_load("resp_search_json.json"))
    data = llm.deep_clean(llm.parse_json_text(r.text))
    hotels = data["accounts"]
    assert len(hotels) == 3
    first = hotels[0]
    # 模型把「([domain](url))」塞进了地址字段：剥掉，URL 记到 _cited
    assert first["paris_address"] == "9 Example Street, 75011 Paris"
    assert first["_cited"] == ["https://www.example.org/hotel-guide/welcome/"]
    assert first["employees"] is None
    assert r.searches == 16


def test_clean_citations_variants():
    assert llm.clean_citations("Plain text") == ("Plain text", [])
    text, urls = llm.clean_citations("About 350 people. ([morning.fr](https://www.example.org/mission?utm_source=openai))")
    assert text == "About 350 people."
    assert urls == ["https://www.example.org/mission"]
    text, urls = llm.clean_citations("Hiring ([a.com](https://a.com/x), [b.com](https://b.com/y)) now")
    assert text == "Hiring now"
    assert urls == ["https://a.com/x", "https://b.com/y"]
    text, urls = llm.clean_citations("See [the jobs page](https://c.com/jobs) for details")
    assert text == "See the jobs page for details"
    assert urls == ["https://c.com/jobs"]


def test_normalize_and_domain():
    assert llm.normalize_url("https://www.Example.com/About/?utm_source=openai#x") == "example.com/About"
    assert llm.normalize_url("example.com/about") == llm.normalize_url("http://www.example.com/about/")
    assert llm.normalize_url("https://a.com/p?id=3&utm_medium=x") == "a.com/p?id=3"
    assert llm.domain_of("https://www.payfit.com/fr/") == "payfit.com"
    assert llm.domain_of("") == ""
    assert llm.clean_display_url("https://a.com/x?utm_source=openai") == "https://a.com/x"


def test_error_and_incomplete_raise():
    with pytest.raises(llm.LLMError):
        llm.parse_response({"error": {"message": "bad model"}})
    with pytest.raises(llm.LLMError):
        llm.parse_response({"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": []})
    with pytest.raises(llm.LLMError):
        llm.parse_json_text("not json")


def test_strict_schema_helpers_require_every_property():
    s = llm.s_obj({"a": llm.s_str(), "b": llm.s_int(nullable=True), "c": llm.s_enum(["x", "y"], nullable=True)})
    assert s["required"] == ["a", "b", "c"] and s["additionalProperties"] is False
    assert s["properties"]["b"]["type"] == ["integer", "null"]
    assert None in s["properties"]["c"]["enum"]


def test_usage_cost():
    prices = {"gpt-6-sol": {"input_per_m": 2.0, "output_per_m": 10.0}, "web_search_per_1k": 10.0}
    cost = llm.usage_cost({"gpt-6-sol-2026-08-01": {"input": 1_000_000, "output": 100_000}}, 100, prices)
    assert cost["usd"] == pytest.approx(2.0 + 1.0 + 1.0)
