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


class SearchError(Exception):
    """A failed search request. R1 uses `retryable` to decide whether to try again."""

    def __init__(self, message: str, status_code: int | None = None, retryable: bool = False):
        self.message = hide_key(message)
        self.status_code = status_code
        self.retryable = retryable
        super().__init__(self.message)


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
        raise SearchError(f"{TAVILY_KEY_ENV} is not set")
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


def error_from_response(response: httpx.Response) -> SearchError:
    """Keep Tavily's own error text, so we can tell a rate limit from a used-up plan."""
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
    retryable = code == 429 or code >= 500
    return SearchError(f"Tavily API error {code}: {text}", code, retryable)


def parse_results(data: dict[str, Any]) -> list[SearchResult]:
    """Turn Tavily's results into SearchResult objects. Results without a URL are skipped."""
    items = data.get("results")
    if not isinstance(items, list):
        raise SearchError("Invalid Tavily response: no results list")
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
    """Run one Tavily search. Raises SearchError on any failure."""
    body = build_request_body(query, excluded_domains)
    # Counted before sending: a failed request may also use quota.
    usage.searches += 1
    try:
        response = client.post(TAVILY_SEARCH_URL, json=body)
    except httpx.TimeoutException as error:
        raise SearchError(f"Tavily request timed out: {error}", retryable=True) from error
    except httpx.TransportError as error:
        raise SearchError(f"Network error: {error}", retryable=True) from error

    if response.status_code != 200:
        raise error_from_response(response)
    try:
        data = response.json()
    except ValueError as error:
        raise SearchError("Invalid Tavily response: not JSON") from error
    if not isinstance(data, dict):
        raise SearchError("Invalid Tavily response: not a JSON object")

    count_credits(data, usage)
    results = parse_results(data)
    # Safety net: exclude_domains is not verified on the free plan (DECISIONS.md, entry 28).
    return [result for result in results if not is_excluded(result.url, excluded_domains)]
