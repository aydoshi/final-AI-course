"""Systems the evaluation can run (V3).

A system is a function that takes a claim and a cache folder and returns a
SystemOutput. The evaluation script knows systems only by name through
SYSTEMS, so a baseline (V4, V5) is added here without changing run_eval.py.
"""

from collections.abc import Callable
from pathlib import Path
from time import monotonic
from typing import Any

from pydantic import model_validator

from evaluation.baselines import (
    NOSEARCH_SYSTEM,
    SEARCH_SYSTEM,
    baseline_fingerprint,
    run_baseline,
)
from factcheck import cache
from factcheck.agent import check_fingerprint, run_agent
from factcheck.llm import Usage
from factcheck.schemas import CheckResult, ErrorKind, Quote, StrictModel, Verdict
from factcheck.search import SearchUsage

# Fact-checking sites are excluded from search in every evaluation run, so a
# system cannot copy a published verdict (PLAN.md, V3). Each domain also
# excludes its subdomains (factcheck.search.is_excluded). Fact-check sections
# of general news sites, such as reuters.com/fact-check or AP Fact Check on
# apnews.com, are paths, not domains: they cannot be excluded without
# excluding the whole news site, so they are not in this list.
FACT_CHECK_DOMAINS = (
    "snopes.com",
    "politifact.com",
    "factcheck.org",
    "fullfact.org",
    "leadstories.com",
    "checkyourfact.com",
    "truthorfiction.com",
    "africacheck.org",
    "factcheck.afp.com",
    "healthfeedback.org",
    "climatefeedback.org",
    "sciencefeedback.co",
)


class RunCost(StrictModel):
    """Time and requests of one uncached run of a system on one claim."""

    seconds: float
    llm_requests: int
    input_tokens: int
    output_tokens: int
    searches: int
    search_credits: int


class SystemOutput(StrictModel):
    verdict: Verdict
    error: str | None = None
    # The evaluation pauses on "quota", so every ERROR must give its kind.
    error_kind: ErrorKind | None = None
    quotes: list[Quote] = []
    links: list[str] = []
    cached: bool = False
    # None when the cost is not known, for example a cached result without its entry.
    cost: RunCost | None = None
    # The system's full result, kept for the analysis in V10.
    details: dict[str, Any] = {}

    @model_validator(mode="after")
    def check_error_kind(self) -> "SystemOutput":
        if (self.verdict == "ERROR") != (self.error_kind is not None):
            raise ValueError("error_kind is required for ERROR and forbidden for a verdict")
        return self


System = Callable[[str, Path], SystemOutput]


def agent_system(claim: str, cache_dir: Path) -> SystemOutput:
    """The real agent: the same run_agent as the CLI, with fact-checking sites excluded."""
    llm_usage = Usage()
    search_usage = SearchUsage()
    started = monotonic()
    result = run_agent(
        claim,
        excluded_domains=FACT_CHECK_DOMAINS,
        llm_usage=llm_usage,
        search_usage=search_usage,
        cache_dir=cache_dir,
    )
    fingerprint = check_fingerprint(FACT_CHECK_DOMAINS)
    return to_output(result, cache_dir, fingerprint, started, llm_usage, search_usage)


def baseline_nosearch_system(claim: str, cache_dir: Path) -> SystemOutput:
    """V4: one model call, no tools, no search."""
    return baseline_system(claim, cache_dir, use_search=False)


def baseline_search_system(claim: str, cache_dir: Path) -> SystemOutput:
    """V5: one search with fact-checking sites excluded, then one model call."""
    return baseline_system(claim, cache_dir, use_search=True)


def baseline_system(claim: str, cache_dir: Path, use_search: bool) -> SystemOutput:
    llm_usage = Usage()
    search_usage = SearchUsage()
    started = monotonic()
    result = run_baseline(
        claim,
        use_search,
        excluded_domains=FACT_CHECK_DOMAINS,
        llm_usage=llm_usage,
        search_usage=search_usage,
        cache_dir=cache_dir,
    )
    fingerprint = baseline_fingerprint(use_search, FACT_CHECK_DOMAINS)
    return to_output(result, cache_dir, fingerprint, started, llm_usage, search_usage)


def to_output(
    result: CheckResult,
    cache_dir: Path,
    fingerprint: str,
    started: float,
    llm_usage: Usage,
    search_usage: SearchUsage,
) -> SystemOutput:
    """A system's CheckResult and the cost of this run, as a SystemOutput."""
    if result.cached:
        # A cached result sent no request; report the cost of the run that made it.
        cost = cached_cost(cache_dir, result.claim, fingerprint)
    else:
        cost = RunCost(
            seconds=round(monotonic() - started, 1),
            llm_requests=llm_usage.requests,
            input_tokens=llm_usage.input_tokens,
            output_tokens=llm_usage.output_tokens,
            searches=search_usage.searches,
            search_credits=search_usage.credits,
        )
    return SystemOutput(
        verdict=result.verdict,
        error=result.error,
        error_kind=result.error_kind,
        quotes=result.quotes,
        links=result.links,
        cached=result.cached,
        cost=cost,
        details=result.model_dump(mode="json"),
    )


def cached_cost(cache_dir: Path, claim: str, fingerprint: str) -> RunCost | None:
    entry = cache.load_check(Path(cache_dir), claim, fingerprint)
    if entry is None:
        return None
    run = entry.run
    return RunCost(
        seconds=run.seconds,
        llm_requests=run.gemini_requests,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        searches=run.tavily_searches,
        search_credits=run.tavily_credits,
    )


SYSTEMS: dict[str, System] = {
    "agent": agent_system,
    NOSEARCH_SYSTEM: baseline_nosearch_system,
    SEARCH_SYSTEM: baseline_search_system,
}
