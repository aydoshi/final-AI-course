import json

import httpx
import pytest

from factcheck import search as search_module
from factcheck.config import (
    SEARCH_DEPTH,
    SEARCH_MAX_RESULTS,
    SEARCH_TIMEOUT_SECONDS,
    TAVILY_KEY_ENV,
    TAVILY_SEARCH_URL,
)
from factcheck.retry import failure_message, with_retries
from factcheck.search import SearchError, SearchUsage, create_client, is_excluded, search

FAKE_KEY = "tvly-fake-key-1234567890"


@pytest.fixture(autouse=True)
def fake_key(monkeypatch):
    monkeypatch.setenv(TAVILY_KEY_ENV, FAKE_KEY)
    # create_client calls load_dotenv; stop it from reading a real .env file.
    monkeypatch.setattr(search_module, "load_dotenv", lambda: None)


class FakeTavily:
    """Stands in for the Tavily server: records requests and returns a prepared answer."""

    def __init__(self, status_code=200, body=None, error=None, text=None):
        self.status_code = status_code
        self.body = body
        self.error = error
        self.text = text
        self.requests = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if self.text is not None:
            return httpx.Response(self.status_code, text=self.text)
        return httpx.Response(self.status_code, json=self.body)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def sent_body(self) -> dict:
        return json.loads(self.requests[-1].content)


def tavily_body(results, credits=1):
    body = {"query": "q", "results": results, "images": [], "response_time": 0.5, "answer": None}
    if credits is not None:
        body["usage"] = {"credits": credits}
    return body


def item(url, title="Title", content="Snippet text"):
    return {"title": title, "url": url, "content": content, "score": 0.9}


def run(fake, usage=None, excluded=()):
    return search(fake.client(), "Eiffel Tower height", usage or SearchUsage(), excluded)


# --- results ---


def test_returns_title_url_and_snippet():
    fake = FakeTavily(body=tavily_body([item("https://example.com/a", "A page", "330 metres")]))

    results = run(fake)

    assert len(results) == 1
    assert results[0].title == "A page"
    assert results[0].url == "https://example.com/a"
    assert results[0].snippet == "330 metres"


def test_result_without_url_is_skipped():
    no_url = {"title": "No link", "content": "text"}
    empty_url = item("   ")
    fake = FakeTavily(body=tavily_body([no_url, empty_url, item("https://example.com/ok")]))

    results = run(fake)

    assert [result.url for result in results] == ["https://example.com/ok"]


def test_missing_title_and_content_become_empty_strings():
    fake = FakeTavily(body=tavily_body([{"url": "https://example.com/x"}]))

    results = run(fake)

    assert results[0].title == ""
    assert results[0].snippet == ""


def test_empty_results_list_is_not_an_error():
    fake = FakeTavily(body=tavily_body([]))

    assert run(fake) == []


def test_response_without_results_list_raises():
    fake = FakeTavily(body={"query": "q", "usage": {"credits": 1}})

    with pytest.raises(SearchError) as info:
        run(fake)

    assert "no results list" in info.value.message
    assert info.value.retryable is False


def test_response_that_is_not_json_raises():
    fake = FakeTavily(text="<html>oops</html>")

    with pytest.raises(SearchError) as info:
        run(fake)

    assert info.value.retryable is False


# --- request ---


def test_request_body_and_url():
    fake = FakeTavily(body=tavily_body([]))

    run(fake, excluded=["snopes.com", "politifact.com"])

    request = fake.requests[0]
    assert request.method == "POST"
    assert str(request.url) == TAVILY_SEARCH_URL
    body = fake.sent_body()
    assert body["query"] == "Eiffel Tower height"
    assert body["search_depth"] == SEARCH_DEPTH
    assert body["max_results"] == SEARCH_MAX_RESULTS
    assert body["include_usage"] is True
    assert body["exclude_domains"] == ["snopes.com", "politifact.com"]


def test_create_client_sets_key_header_and_timeout():
    client = create_client()

    assert client.headers["Authorization"] == f"Bearer {FAKE_KEY}"
    assert client.timeout.read == SEARCH_TIMEOUT_SECONDS


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv(TAVILY_KEY_ENV)

    with pytest.raises(SearchError) as info:
        create_client()

    assert TAVILY_KEY_ENV in info.value.message


# --- excluded domains ---


def test_our_filter_removes_excluded_domains_that_tavily_returned():
    fake = FakeTavily(
        body=tavily_body(
            [
                item("https://www.snopes.com/fact-check/x"),
                item("https://snopes.com/y"),
                item("https://news.SNOPES.com/z"),
                item("https://notsnopes.com/a"),
                item("https://example.com/b"),
            ]
        )
    )

    results = run(fake, excluded=["snopes.com"])

    assert [result.url for result in results] == ["https://notsnopes.com/a", "https://example.com/b"]


def test_is_excluded_with_empty_list():
    assert is_excluded("https://snopes.com/a", []) is False


def test_is_excluded_does_not_match_domain_in_path():
    assert is_excluded("https://example.com/snopes.com", ["snopes.com"]) is False


# --- usage ---


def test_counts_searches_and_credits():
    usage = SearchUsage()
    fake = FakeTavily(body=tavily_body([], credits=1))

    run(fake, usage)
    run(fake, usage)

    assert usage.searches == 2
    assert usage.credits == 2
    assert usage.searches_without_credit_info == 0


def test_missing_credit_info_is_counted_separately():
    usage = SearchUsage()
    fake = FakeTavily(body=tavily_body([], credits=None))

    run(fake, usage)

    assert usage.searches == 1
    assert usage.credits == 0
    assert usage.searches_without_credit_info == 1


def test_failed_search_is_still_counted():
    usage = SearchUsage()
    fake = FakeTavily(status_code=500, body={"detail": {"error": "Internal Server Error"}})

    with pytest.raises(SearchError):
        run(fake, usage)

    assert usage.searches == 1


# --- errors ---


@pytest.mark.parametrize(
    "status_code, retryable",
    [(400, False), (401, False), (432, False), (433, False), (429, True), (500, True), (503, True)],
)
def test_api_errors(status_code, retryable):
    fake = FakeTavily(status_code=status_code, body={"detail": {"error": "Plan limit reached"}})

    with pytest.raises(SearchError) as info:
        run(fake)

    assert info.value.status_code == status_code
    assert info.value.retryable is retryable
    assert "Plan limit reached" in info.value.message


def test_validation_error_with_list_detail():
    detail = [{"type": "missing", "loc": ["body", "query"], "msg": "Field required"}]
    fake = FakeTavily(status_code=422, body={"detail": detail})

    with pytest.raises(SearchError) as info:
        run(fake)

    assert info.value.status_code == 422
    assert "Field required" in info.value.message


def test_timeout_is_retryable():
    fake = FakeTavily(error=httpx.ReadTimeout("timed out"))

    with pytest.raises(SearchError) as info:
        run(fake)

    assert info.value.retryable is True
    assert "timed out" in info.value.message


def test_network_error_is_retryable():
    fake = FakeTavily(error=httpx.ConnectError("connection refused"))

    with pytest.raises(SearchError) as info:
        run(fake)

    assert info.value.retryable is True


# --- R1: error kinds, Retry-After, retries ---


def caught(fake) -> SearchError:
    with pytest.raises(SearchError) as info:
        run(fake)
    return info.value


class SequenceTavily(FakeTavily):
    """Answers with the prepared (status, headers) pairs in order, then 200 with results."""

    def __init__(self, failures):
        super().__init__()
        self.failures = list(failures)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.failures:
            status, headers = self.failures.pop(0)
            return httpx.Response(status, headers=headers, json={"detail": {"error": "Rate limited"}})
        return httpx.Response(200, json=tavily_body([item("https://example.com/a")]))


@pytest.mark.parametrize(
    "status_code, kind",
    [(429, "quota"), (432, "quota"), (433, "quota"), (400, "config"), (401, "config"),
     (422, "config"), (500, "service"), (503, "service"), (302, "service")],
)
def test_error_kinds(status_code, kind):
    error = caught(FakeTavily(status_code=status_code, body={"detail": {"error": "Some text"}}))
    assert error.kind == kind
    assert error.message.startswith("Tavily ")
    assert "Some text" in error.message


@pytest.mark.parametrize("status_code", [432, 433])
def test_plan_limit_is_not_retryable_and_says_why(status_code):
    error = caught(FakeTavily(status_code=status_code, body={"detail": {"error": "This request exceeds your plan's set usage limit."}}))
    assert error.retryable is False
    assert "usage limit reached" in error.message
    assert "Waiting will not help" in error.message


def test_429_uses_the_retry_after_header():
    fake = SequenceTavily([(429, {"Retry-After": "30"})])
    error = caught(fake)
    assert error.retryable is True
    assert error.retry_after == 30.0
    assert "Waiting a minute should help" in error.message


@pytest.mark.parametrize("header", [{}, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, {"Retry-After": "-1"}])
def test_429_without_a_usable_retry_after(header):
    error = caught(SequenceTavily([(429, header)]))
    assert error.retryable is True
    assert error.retry_after is None


def test_401_says_check_the_key():
    error = caught(FakeTavily(status_code=401, body={"detail": {"error": "Unauthorized"}}))
    assert error.retryable is False
    assert TAVILY_KEY_ENV in error.message
    assert "Waiting will not help" in error.message


@pytest.mark.parametrize(
    "error, text",
    [(httpx.ReadTimeout("timed out"), "Tavily did not answer within"),
     (httpx.ConnectError("refused"), "Could not reach Tavily")],
)
def test_network_errors_are_network_kind(error, text):
    caught_error = caught(FakeTavily(error=error))
    assert caught_error.kind == "network"
    assert text in caught_error.message


def test_invalid_response_is_a_service_error():
    assert caught(FakeTavily(text="<html>oops</html>")).kind == "service"


def test_missing_key_is_a_config_error(monkeypatch):
    monkeypatch.delenv(TAVILY_KEY_ENV)
    with pytest.raises(SearchError) as info:
        create_client()
    assert info.value.kind == "config"
    assert "Waiting will not help" in info.value.message


def test_every_attempt_is_counted_in_usage():
    fake = SequenceTavily([(429, {"Retry-After": "1"}), (503, {})])
    usage = SearchUsage()
    waits = []
    results = with_retries(lambda: search(fake.client(), "q", usage), sleep=waits.append)
    assert [result.url for result in results] == ["https://example.com/a"]
    assert usage.searches == 3
    assert usage.credits == 1  # only the successful search reported credits
    assert waits == [1.0, 4]  # Tavily's delay, then our second wait


def test_plan_limit_is_sent_only_once():
    fake = SequenceTavily([(432, {})])
    usage = SearchUsage()
    with pytest.raises(SearchError):
        with_retries(lambda: search(fake.client(), "q", usage), sleep=lambda seconds: None)
    assert len(fake.requests) == 1
    assert usage.searches == 1


@pytest.mark.parametrize("status_code", [400, 401, 429, 432, 433, 500])
def test_key_never_appears_in_any_error_message(status_code):
    error = caught(FakeTavily(status_code=status_code, body={"detail": {"error": f"Key {FAKE_KEY} failed"}}))
    error.attempts = 4
    for text in (error.message, str(error), failure_message(error)):
        assert FAKE_KEY not in text


def test_key_never_appears_in_a_network_error():
    error = caught(FakeTavily(error=httpx.ConnectError(f"Bearer {FAKE_KEY} refused")))
    assert FAKE_KEY not in failure_message(error)


def test_key_is_hidden_in_error_message():
    fake = FakeTavily(status_code=401, body={"detail": {"error": f"Invalid key {FAKE_KEY}"}})

    with pytest.raises(SearchError) as info:
        run(fake)

    assert FAKE_KEY not in info.value.message
    assert FAKE_KEY not in str(info.value)
    assert "***" in info.value.message
