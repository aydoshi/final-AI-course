from datetime import datetime, timezone

import pytest
from google.genai import types
from pydantic import ValidationError

from evaluation import systems
from evaluation.systems import FACT_CHECK_DOMAINS, RunCost, SystemOutput, agent_system
from factcheck import agent, cache
from factcheck.agent import check_fingerprint
from factcheck.llm import LLMResponse, ToolCall
from factcheck.schemas import CheckResult, Quote
from factcheck.search import SearchResult, is_excluded

CLAIM = "The James Webb Space Telescope was launched on 25 December 2021."
QUOTE = Quote(
    text="launched on 25 December 2021",
    url="https://example.com/webb",
    stance="supports",
    found_on_page=True,
)


def true_result(**changes) -> CheckResult:
    values = {"claim": CLAIM, "verdict": "TRUE", "proposed_verdict": "TRUE", "quotes": [QUOTE]}
    values.update(changes)
    return CheckResult(**values)


class FakeRunAgent:
    """Stands in for run_agent: records its arguments and adds to the usage counters."""

    def __init__(self, result: CheckResult, requests: int = 0, searches: int = 0):
        self.result = result
        self.requests = requests
        self.searches = searches
        self.kwargs = {}

    def __call__(self, claim, **kwargs):
        self.kwargs = kwargs
        kwargs["llm_usage"].requests += self.requests
        kwargs["llm_usage"].input_tokens += 100 * self.requests
        kwargs["llm_usage"].output_tokens += 10 * self.requests
        kwargs["search_usage"].searches += self.searches
        kwargs["search_usage"].credits += self.searches
        return self.result


# --- excluded domains ---


@pytest.mark.parametrize(
    "url",
    [
        "https://www.snopes.com/fact-check/webb/",
        "https://www.politifact.com/factchecks/2024/",
        "https://www.factcheck.org/2021/12/x/",
        "https://fullfact.org/online/x/",
        "https://factcheck.afp.com/doc.afp.com.123",
    ],
)
def test_fact_checking_sites_are_excluded(url):
    assert is_excluded(url, FACT_CHECK_DOMAINS)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.reuters.com/fact-check/x",  # a path of a news site, kept on purpose
        "https://science.nasa.gov/missions/webb/",
        "https://en.wikipedia.org/wiki/James_Webb_Space_Telescope",
        "https://notsnopes.com/x",  # only the domain and its subdomains are excluded
    ],
)
def test_other_sites_are_not_excluded(url):
    assert not is_excluded(url, FACT_CHECK_DOMAINS)


def test_domains_are_plain_lower_case_hosts():
    assert len(set(FACT_CHECK_DOMAINS)) == len(FACT_CHECK_DOMAINS)
    for domain in FACT_CHECK_DOMAINS:
        assert domain == domain.strip().lower()
        assert "/" not in domain and not domain.startswith("www.")


# --- the agent system ---


def test_agent_system_excludes_fact_checking_sites_and_uses_the_given_cache(tmp_path, monkeypatch):
    fake = FakeRunAgent(true_result(), requests=4, searches=2)
    monkeypatch.setattr(systems, "run_agent", fake)

    output = agent_system(CLAIM, tmp_path / "cache")

    assert fake.kwargs["excluded_domains"] == FACT_CHECK_DOMAINS
    assert fake.kwargs["cache_dir"] == tmp_path / "cache"
    assert output.verdict == "TRUE"
    assert output.quotes == [QUOTE]
    assert output.links == ["https://example.com/webb"]
    assert output.cached is False
    assert output.details["proposed_verdict"] == "TRUE"
    cost = output.cost
    assert (cost.llm_requests, cost.input_tokens, cost.output_tokens) == (4, 400, 40)
    assert (cost.searches, cost.search_credits) == (2, 2)
    assert cost.seconds >= 0


def test_agent_error_keeps_its_kind(tmp_path, monkeypatch):
    error = CheckResult(claim=CLAIM, verdict="ERROR", error="Gemini quota used up.", error_kind="quota")
    monkeypatch.setattr(systems, "run_agent", FakeRunAgent(error, requests=1))

    output = agent_system(CLAIM, tmp_path)

    assert (output.verdict, output.error_kind, output.error) == ("ERROR", "quota", "Gemini quota used up.")
    assert output.cost.llm_requests == 1


def test_cached_result_reports_the_cost_of_the_run_that_made_it(tmp_path, monkeypatch):
    run = cache.RunStats(
        seconds=12.5,
        gemini_requests=5,
        input_tokens=9000,
        output_tokens=300,
        tavily_searches=2,
        tavily_credits=2,
        tavily_searches_without_credit_info=0,
    )
    cache.save_check(tmp_path, CLAIM, check_fingerprint(FACT_CHECK_DOMAINS), true_result(), run)
    cached = true_result(cached=True, cached_at=datetime.now(timezone.utc))
    monkeypatch.setattr(systems, "run_agent", FakeRunAgent(cached))

    output = agent_system(CLAIM, tmp_path)

    assert output.cached is True
    assert output.cost == RunCost(
        seconds=12.5, llm_requests=5, input_tokens=9000, output_tokens=300, searches=2, search_credits=2
    )


def test_cached_result_without_its_entry_has_unknown_cost(tmp_path, monkeypatch):
    cached = true_result(cached=True, cached_at=datetime.now(timezone.utc))
    monkeypatch.setattr(systems, "run_agent", FakeRunAgent(cached))

    assert agent_system(CLAIM, tmp_path).cost is None


def test_real_run_agent_sends_the_excluded_domains_to_search(tmp_path, monkeypatch):
    """The agent system calls the same run_agent as the CLI; only Gemini and Tavily are fakes."""
    excluded_seen = []

    def fake_search(client, query, usage, excluded_domains=()):
        excluded_seen.append(tuple(excluded_domains))
        usage.searches += 1
        usage.credits += 1
        return [SearchResult(title="Webb", url="https://example.com/webb", snippet="Launched in 2021.")]

    replies = [
        [ToolCall(name="search", arguments={"query": "Webb launch date"})],
        [ToolCall(name="finish", arguments={"verdict": "NOT ENOUGH DATA", "explanation": "No page read.", "quotes": []})],
    ]

    def fake_llm(client, messages, system_prompt, tools, usage, force_tool=None):
        usage.requests += 1
        calls = replies.pop(0)
        parts = [types.Part(function_call=types.FunctionCall(name=c.name, args=c.arguments)) for c in calls]
        return LLMResponse(
            tool_calls=calls,
            text="",
            input_tokens=1,
            output_tokens=1,
            model_content=types.Content(role="model", parts=parts),
        )

    monkeypatch.setattr(agent, "call_llm", fake_llm)
    monkeypatch.setattr(agent, "search", fake_search)
    for name in ("create_llm_client", "create_search_client", "create_page_client"):
        monkeypatch.setattr(agent, name, lambda: None)

    output = agent_system(CLAIM, tmp_path / "cache")

    assert excluded_seen == [FACT_CHECK_DOMAINS]
    assert output.verdict == "NOT ENOUGH DATA"
    assert (output.cost.llm_requests, output.cost.searches) == (2, 1)
    # The check was saved in the given folder, not in the default .cache.
    assert list((tmp_path / "cache" / cache.CHECKS).iterdir())


# --- SystemOutput ---


def test_error_output_needs_an_error_kind():
    with pytest.raises(ValidationError):
        SystemOutput(verdict="ERROR", error="failed")


def test_verdict_output_must_not_have_an_error_kind():
    with pytest.raises(ValidationError):
        SystemOutput(verdict="TRUE", error_kind="network")
