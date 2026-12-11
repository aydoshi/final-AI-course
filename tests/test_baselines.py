"""Baselines V4 and V5. Gemini and Tavily are fakes: no network, no keys."""

import csv
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from google.genai import errors, types

from evaluation import baselines, run_eval
from evaluation.baselines import (
    NOSEARCH_PROMPT,
    SEARCH_PROMPT,
    baseline_fingerprint,
    parse_verdict,
    run_baseline,
)
from evaluation.systems import FACT_CHECK_DOMAINS, SYSTEMS, baseline_nosearch_system, baseline_search_system
from factcheck import agent, retry
from factcheck.agent import check_fingerprint, first_message
from factcheck.search import SearchError, SearchResult

CLAIM = "The James Webb Space Telescope was launched on 25 December 2021."
RESULTS = [
    SearchResult(title="Webb launch", url="https://example.com/webb", snippet="Webb lifted off on 25 December 2021."),
    SearchResult(title="NASA Webb", url="https://science.nasa.gov/webb", snippet="Launched from French Guiana."),
]
DEV_CLAIMS = Path(__file__).parent.parent / "evaluation" / "dev_claims.csv"


def text_response(text: str) -> types.GenerateContentResponse:
    content = types.Content(role="model", parts=[types.Part.from_text(text=text)])
    usage = types.GenerateContentResponseUsageMetadata(prompt_token_count=50, candidates_token_count=7)
    return types.GenerateContentResponse(candidates=[types.Candidate(content=content)], usage_metadata=usage)


class FakeModel:
    """Stands in for genai.Client: records each request, returns prepared answers in order."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []
        self.models = SimpleNamespace(generate_content=self.generate_content)

    def generate_content(self, **kwargs):
        self.requests.append(kwargs)
        if not self.answers:
            raise AssertionError("the baseline made more model calls than the test prepared")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, types.GenerateContentResponse):
            return answer
        return text_response(answer)


class FakeSearch:
    """Stands in for factcheck.search.search: records each call."""

    def __init__(self, results=None, error=None):
        self.results = RESULTS if results is None else results
        self.error = error
        self.calls = []

    def __call__(self, client, query, usage, excluded_domains=()):
        self.calls.append({"query": query, "excluded_domains": tuple(excluded_domains)})
        usage.searches += 1
        usage.credits += 1
        if self.error is not None:
            raise self.error
        return self.results


@pytest.fixture
def fakes(monkeypatch):
    """Replace Gemini and Tavily for run_baseline and the baseline systems."""

    def install(*answers, search=None):
        model = FakeModel(*answers)
        search = search or FakeSearch()
        monkeypatch.setattr(baselines, "create_llm_client", lambda: model)
        monkeypatch.setattr(baselines, "create_search_client", lambda: SimpleNamespace(close=lambda: None))
        monkeypatch.setattr(baselines, "search", search)
        # Retries happen without waiting.
        monkeypatch.setattr(
            baselines, "with_retries", lambda operation: retry.with_retries(operation, sleep=lambda s: None)
        )
        return model, search

    return install


# --- parsing the verdict ---


@pytest.mark.parametrize(
    "text, verdict",
    [
        ("It launched then.\nVERDICT: TRUE", "TRUE"),
        ("Wrong date.\nVERDICT: FALSE", "FALSE"),
        ("I do not know.\nVERDICT: NOT ENOUGH DATA", "NOT ENOUGH DATA"),
        ("Reason.\n**VERDICT: TRUE**", "TRUE"),
        ("Reason.\n**VERDICT:** false", "FALSE"),
        ("Reason.\n  verdict:   not  enough   data  ", "NOT ENOUGH DATA"),
        ("VERDICT: TRUE\nReason.\nVERDICT: TRUE", "TRUE"),
    ],
)
def test_verdict_line_is_parsed(text, verdict):
    assert parse_verdict(text) == verdict


@pytest.mark.parametrize(
    "text",
    [
        "",
        "The claim is true.",
        "VERDICT: MOSTLY TRUE",
        "VERDICT: TRUE because of the launch",  # not a line of its own
        "The verdict: TRUE is what I think",
        "VERDICT: TRUE\nVERDICT: FALSE",  # lines that disagree
        "VERDICT: ERROR",  # ERROR is not a verdict the model may give
    ],
)
def test_no_valid_verdict_line_gives_none(text):
    assert parse_verdict(text) is None


# --- baseline-nosearch (V4) ---


def test_nosearch_makes_one_model_call_with_no_tools_and_no_search(fakes):
    model, search = fakes("It launched on that day.\nVERDICT: TRUE")

    result = run_baseline(CLAIM, use_search=False)

    assert len(model.requests) == 1
    request = model.requests[0]
    assert request["config"].tools is None
    assert request["config"].system_instruction == NOSEARCH_PROMPT
    assert CLAIM in request["contents"][0].parts[0].text
    assert search.calls == []
    assert result.verdict == "TRUE"
    assert result.steps == []


def test_true_without_quotes_is_not_downgraded(fakes):
    """Baselines produce no quotes, so the verdict rules are not applied (PLAN.md, V4)."""
    fakes("Wrong year.\nVERDICT: FALSE")

    result = run_baseline(CLAIM, use_search=False)

    assert (result.verdict, result.proposed_verdict) == ("FALSE", "FALSE")
    assert result.quotes == []
    assert result.explanation == "Wrong year.\nVERDICT: FALSE"


def test_garbage_answer_is_error_not_a_crash(fakes):
    fakes("I think it might be true, hard to say!")

    result = run_baseline(CLAIM, use_search=False)

    assert (result.verdict, result.error_kind) == ("ERROR", "model")
    assert "no VERDICT line" in result.error
    assert result.explanation == "I think it might be true, hard to say!"


def test_empty_model_answer_is_error(fakes):
    fakes(types.GenerateContentResponse(candidates=[]))

    result = run_baseline(CLAIM, use_search=False)

    assert (result.verdict, result.error_kind) == ("ERROR", "model")


def test_api_error_keeps_its_kind(fakes):
    model, _ = fakes(errors.ClientError(403, {"error": {"message": "API key not valid"}}))

    result = run_baseline(CLAIM, use_search=False)

    assert (result.verdict, result.error_kind) == ("ERROR", "config")
    assert len(model.requests) == 1  # a config error is not retried


def test_rate_limit_is_retried_and_counted(fakes):
    rate_limit = errors.ClientError(429, {"error": {"message": "Too Many Requests"}})
    model, _ = fakes(rate_limit, "VERDICT: TRUE")
    usage = baselines.Usage()

    result = run_baseline(CLAIM, use_search=False, llm_usage=usage)

    assert result.verdict == "TRUE"
    assert usage.requests == 2  # the retry uses quota, as for the agent


# --- baseline-search (V5) ---


def test_search_baseline_makes_one_search_and_one_model_call(fakes):
    model, search = fakes("The snippet gives the date.\nVERDICT: TRUE")

    result = run_baseline(CLAIM, use_search=True, excluded_domains=FACT_CHECK_DOMAINS)

    assert search.calls == [{"query": CLAIM, "excluded_domains": FACT_CHECK_DOMAINS}]
    assert len(model.requests) == 1
    request = model.requests[0]
    assert request["config"].tools is None
    assert request["config"].system_instruction == SEARCH_PROMPT
    sent = request["contents"][0].parts[0].text
    for item in RESULTS:
        assert item.url in sent and item.snippet in sent and item.title in sent
    assert result.verdict == "TRUE"
    assert [(s.action, s.argument) for s in result.steps] == [("search", CLAIM)]
    assert result.quotes == []


def test_search_with_no_results_still_asks_the_model(fakes):
    model, _ = fakes("Nothing found.\nVERDICT: NOT ENOUGH DATA", search=FakeSearch(results=[]))

    result = run_baseline(CLAIM, use_search=True)

    assert baselines.NO_RESULTS_TEXT in model.requests[0]["contents"][0].parts[0].text
    assert result.verdict == "NOT ENOUGH DATA"


def test_search_error_is_error_and_no_model_call(fakes):
    failing = FakeSearch(error=SearchError("Tavily usage limit reached (HTTP 432).", "quota", 432))
    model, _ = fakes(search=failing)

    result = run_baseline(CLAIM, use_search=True)

    assert (result.verdict, result.error_kind) == ("ERROR", "quota")
    assert model.requests == []


def test_retry_after_a_model_error_reuses_the_cached_search(fakes, tmp_path):
    model, search = fakes("no verdict here", "VERDICT: FALSE")

    first = run_baseline(CLAIM, use_search=True, cache_dir=tmp_path)
    second = run_baseline(CLAIM, use_search=True, cache_dir=tmp_path)

    assert (first.verdict, second.verdict) == ("ERROR", "FALSE")
    assert len(search.calls) == 1
    assert second.steps[0].summary.endswith("(from cache)")


# --- today's date in the first message ---


@pytest.mark.parametrize("use_search", [False, True])
def test_first_message_has_todays_date_like_the_agent(fakes, monkeypatch, use_search):
    model, _ = fakes("VERDICT: TRUE")
    monkeypatch.setattr(baselines, "today", lambda: date(2031, 5, 17))

    run_baseline(CLAIM, use_search)

    sent = model.requests[0]["contents"][0].parts[0].text
    assert sent.startswith(first_message(CLAIM, date(2031, 5, 17)))
    assert "Today's date: 2031-05-17" in sent


@pytest.mark.parametrize("use_search", [False, True])
def test_cached_baseline_is_found_on_another_day(fakes, tmp_path, monkeypatch, use_search):
    """The date is not part of the fingerprint, as for the agent (DECISIONS.md, entry 52)."""
    model, _ = fakes("VERDICT: TRUE")  # only one answer is prepared
    monkeypatch.setattr(baselines, "today", lambda: date(2031, 5, 17))
    run_baseline(CLAIM, use_search, cache_dir=tmp_path)
    monkeypatch.setattr(baselines, "today", lambda: date(2031, 5, 18))

    second = run_baseline(CLAIM, use_search, cache_dir=tmp_path)

    assert second.cached is True
    assert len(model.requests) == 1


def test_agent_source_is_part_of_the_baseline_fingerprint():
    """The first message comes from agent.py, so a change there must reset the baseline cache."""
    assert Path(agent.__file__).resolve() in [path.resolve() for path in baselines.FINGERPRINT_SOURCES]


# --- cache ---


@pytest.mark.parametrize("use_search", [False, True])
def test_cache_hit_sends_no_second_request(fakes, tmp_path, use_search):
    model, search = fakes("VERDICT: TRUE")  # only one answer is prepared

    first = run_baseline(CLAIM, use_search, cache_dir=tmp_path)
    second = run_baseline(CLAIM, use_search, cache_dir=tmp_path)

    assert (first.cached, second.cached) == (False, True)
    assert second.verdict == "TRUE"
    assert len(model.requests) == 1
    assert len(search.calls) == (1 if use_search else 0)


def test_error_is_not_cached(fakes, tmp_path):
    model, _ = fakes("garbage", "VERDICT: TRUE")

    run_baseline(CLAIM, use_search=False, cache_dir=tmp_path)
    result = run_baseline(CLAIM, use_search=False, cache_dir=tmp_path)

    assert (result.verdict, result.cached) == ("TRUE", False)
    assert len(model.requests) == 2


def test_each_system_has_its_own_cache_key():
    keys = {
        baseline_fingerprint(False, FACT_CHECK_DOMAINS),
        baseline_fingerprint(True, FACT_CHECK_DOMAINS),
        check_fingerprint(FACT_CHECK_DOMAINS),
    }
    assert len(keys) == 3


def test_one_baseline_never_uses_the_other_baselines_entry(fakes, tmp_path):
    model, _ = fakes("VERDICT: TRUE", "VERDICT: FALSE")

    nosearch = run_baseline(CLAIM, use_search=False, cache_dir=tmp_path)
    with_search = run_baseline(CLAIM, use_search=True, cache_dir=tmp_path)

    assert (nosearch.verdict, with_search.verdict) == ("TRUE", "FALSE")
    assert with_search.cached is False
    assert len(model.requests) == 2


def test_search_cache_key_depends_on_the_excluded_domains():
    assert baseline_fingerprint(True, ["snopes.com"]) != baseline_fingerprint(True, [])
    # The no-search baseline does not search, so the domains do not matter to it.
    assert baseline_fingerprint(False, ["snopes.com"]) == baseline_fingerprint(False, [])


# --- the evaluation systems ---


def test_both_baselines_are_registered():
    assert SYSTEMS["baseline-nosearch"] is baseline_nosearch_system
    assert SYSTEMS["baseline-search"] is baseline_search_system


def test_nosearch_system_reports_requests_and_time(fakes, tmp_path):
    fakes("VERDICT: TRUE")

    output = baseline_nosearch_system(CLAIM, tmp_path)

    assert (output.verdict, output.quotes, output.links, output.cached) == ("TRUE", [], [], False)
    cost = output.cost
    assert (cost.llm_requests, cost.input_tokens, cost.output_tokens) == (1, 50, 7)
    assert (cost.searches, cost.search_credits) == (0, 0)
    assert cost.seconds >= 0


def test_search_system_excludes_fact_checking_sites_and_reports_cost(fakes, tmp_path):
    _, search = fakes("VERDICT: FALSE")

    output = baseline_search_system(CLAIM, tmp_path)

    assert search.calls[0]["excluded_domains"] == FACT_CHECK_DOMAINS
    assert (output.verdict, output.quotes, output.links) == ("FALSE", [], [])
    assert (output.cost.llm_requests, output.cost.searches, output.cost.search_credits) == (1, 1, 1)
    assert output.details["steps"][0]["action"] == "search"


def test_cached_system_result_keeps_the_cost_of_the_run_that_made_it(fakes, tmp_path):
    fakes("VERDICT: TRUE")

    first = baseline_search_system(CLAIM, tmp_path)
    second = baseline_search_system(CLAIM, tmp_path)

    assert second.cached is True
    assert (second.cost.llm_requests, second.cost.searches) == (1, 1)
    assert second.cost.input_tokens == first.cost.input_tokens


def test_system_error_has_a_kind(fakes, tmp_path):
    fakes("no verdict")

    output = baseline_nosearch_system(CLAIM, tmp_path)

    assert (output.verdict, output.error_kind) == ("ERROR", "model")
    assert output.cost.llm_requests == 1


@pytest.mark.parametrize("system", ["baseline-nosearch", "baseline-search"])
def test_run_eval_runs_a_baseline_on_the_dev_claims(fakes, tmp_path, monkeypatch, capsys, system):
    """The dev claims file is its own labels file (DECISIONS.md, entry 48)."""
    with DEV_CLAIMS.open(encoding="utf-8-sig", newline="") as file:
        claim_count = len(list(csv.DictReader(file)))
    fakes(*["Reason.\nVERDICT: TRUE"] * claim_count)
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)
    args = ["run", "--claims", str(DEV_CLAIMS), "--labels", str(DEV_CLAIMS), "--system", system, "--run-id", "b1"]

    assert run_eval.main(args) == run_eval.EXIT_DONE

    out = capsys.readouterr().out
    assert f"System: {system}" in out
    metrics = json.loads((tmp_path / "b1" / run_eval.METRICS_FILE).read_text(encoding="utf-8"))
    assert metrics["claims"] == claim_count
    assert metrics["cost"]["claims"] == claim_count
    assert metrics["cost"]["mean"]["llm_requests"] == 1
    assert metrics["cost"]["mean"]["searches"] == (1 if system == "baseline-search" else 0)
    lines = (tmp_path / "b1" / run_eval.RESULTS_FILE).read_text(encoding="utf-8").splitlines()
    assert all(json.loads(line)["quotes"] == [] for line in lines)
