import os
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel

from factcheck.config import (
    SEARCH_DEPTH,
    SEARCH_MAX_RESULTS,
    SEARCH_TIMEOUT_SECONDS,
    TAVILY_KEY_ENV,
    TAVILY_SEARCH_URL,
)
from factcheck.retry import ServiceError
from factcheck.schemas import ErrorKind

# Tavily's own codes: 432 is a key or plan limit, 433 the pay-as-you-go limit.
PLAN_LIMIT_CODES = (432, 433)


class SearchError(ServiceError):
    """A failed Tavily request. The key is removed from the message."""

    def __init__(
        self,
        message: str,
        kind: ErrorKind,
        status_code: int | None = None,
        retryable: bool = False,
        retry_after: float | None = None,
    ):
        super().__init__(hide_key(message), kind, status_code, retryable, retry_after)


class SearchResult(BaseModel):
    title: str
    url: str
    snippet: str


class SearchUsage(BaseModel):
    searches: int = 0
    credits: int = 0
    # Searches whose response did not report credits, so `credits` may be too low.
    searches_without_credit_info: int = 0


def hide_key(text: str) -> str:
    """Replace the API key value with *** if it appears in the text."""
    key = os.environ.get(TAVILY_KEY_ENV, "")
    if key:
        return text.replace(key, "***")
    return text


def read_api_key() -> str:
    key = os.environ.get(TAVILY_KEY_ENV, "").strip()
    if not key:
        raise SearchError(
            f"Tavily API key is missing: {TAVILY_KEY_ENV} is not set. "
            "Add it to the .env file. Waiting will not help.",
            "config",
        )
    return key


def create_client() -> httpx.Client:
    load_dotenv()
    headers = {"Authorization": f"Bearer {read_api_key()}"}
    return httpx.Client(headers=headers, timeout=SEARCH_TIMEOUT_SECONDS)


def build_request_body(query: str, excluded_domains: Sequence[str]) -> dict[str, Any]:
    return {
        "query": query,
        "search_depth": SEARCH_DEPTH,
        "max_results": SEARCH_MAX_RESULTS,
        "include_answer": False,
        "include_raw_content": False,
        # Asks Tavily to report the credits this search used.
        "include_usage": True,
        "exclude_domains": list(excluded_domains),
    }


def is_excluded(url: str, excluded_domains: Sequence[str]) -> bool:
    """True if the URL's host is an excluded domain or one of its subdomains."""
    host = (urlparse(url).hostname or "").lower()
    for domain in excluded_domains:
        domain = domain.strip().lower()
        if host == domain or host.endswith("." + domain):
            return True
    return False


def retry_after_seconds(response: httpx.Response) -> float | None:
    """Seconds from the Retry-After header. Tavily documents it as a number of
    seconds; any other form gives None, and our own waits are used."""
    value = response.headers.get("Retry-After", "").strip()
    return float(value) if value.isdigit() else None


def error_from_response(response: httpx.Response) -> SearchError:
    """The status code decides the kind; Tavily's own text is kept for the reader."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, dict) and "error" in detail:
        text = str(detail["error"])
    elif detail is not None:
        text = str(detail)  # 422 gives a list of invalid fields
    else:
        text = response.text[:300]
    code = response.status_code
    api_text = f"Tavily's message: {text}"
    if code == 429:
        return SearchError(
            f"Tavily rate limit reached (HTTP 429). Waiting a minute should help. {api_text}",
            "quota",
            code,
            retryable=True,
            retry_after=retry_after_seconds(response),
        )
    if code in PLAN_LIMIT_CODES:
        return SearchError(
            f"Tavily usage limit reached (HTTP {code}): the plan, key or pay-as-you-go limit "
            f"is used up. Waiting will not help until the limit renews. {api_text}",
            "quota",
            code,
        )
    if code >= 500:
        return SearchError(
            f"Tavily service failed (HTTP {code}). This is usually temporary; "
            f"trying again later may help. {api_text}",
            "service",
            code,
            retryable=True,
        )
    if 400 <= code < 500:
        return SearchError(
            f"Tavily refused the request (HTTP {code}). Check {TAVILY_KEY_ENV} and the "
            f"search settings in config.py. Waiting will not help. {api_text}",
            "config",
            code,
        )
    return SearchError(f"Tavily sent an unexpected answer (HTTP {code}). {api_text}", "service", code)


def parse_results(data: dict[str, Any]) -> list[SearchResult]:
    """Turn Tavily's results into SearchResult objects. Results without a URL are skipped."""
    items = data.get("results")
    if not isinstance(items, list):
        raise SearchError("Invalid Tavily response: no results list", "service")
    results = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or not url.strip():
            continue
        results.append(
            SearchResult(
                title=str(item.get("title") or ""),
                url=url.strip(),
                snippet=str(item.get("content") or ""),
            )
        )
    return results


def count_credits(data: dict[str, Any], usage: SearchUsage) -> None:
    usage_field = data.get("usage")
    credits = usage_field.get("credits") if isinstance(usage_field, dict) else None
    if isinstance(credits, int) and not isinstance(credits, bool):
        usage.credits += credits
    else:
        usage.searches_without_credit_info += 1


def search(
    client: httpx.Client,
    query: str,
    usage: SearchUsage,
    excluded_domains: Sequence[str] = (),
) -> list[SearchResult]:
    """Run one Tavily search, with no retry. Raises SearchError on any failure."""
    body = build_request_body(query, excluded_domains)
    # Counted before sending: a failed request may also use quota.
    usage.searches += 1
    try:
        response = client.post(TAVILY_SEARCH_URL, json=body)
    # A timeout is also a TransportError, so it is caught first.
    except httpx.TimeoutException as error:
        raise SearchError(
            f"Tavily did not answer within {SEARCH_TIMEOUT_SECONDS} seconds "
            f"(timed out: {error}). Trying again later may help.",
            "network",
            retryable=True,
        ) from error
    except httpx.TransportError as error:
        raise SearchError(
            f"Could not reach Tavily: network error ({error}). Check the internet connection "
            "and proxy settings; trying again later may help.",
            "network",
            retryable=True,
        ) from error

    if response.status_code != 200:
        raise error_from_response(response)
    try:
        data = response.json()
    except ValueError as error:
        raise SearchError("Invalid Tavily response: not JSON", "service") from error
    if not isinstance(data, dict):
        raise SearchError("Invalid Tavily response: not a JSON object", "service")

    count_credits(data, usage)
    results = parse_results(data)
    # Safety net: exclude_domains is not verified on the free plan (DECISIONS.md, entry 28).
    return [result for result in results if not is_excluded(result.url, excluded_domains)]
