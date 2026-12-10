from types import SimpleNamespace

import httpx
import httpx2
import pytest
from google.genai import errors, types

from factcheck import llm
from factcheck.config import GEMINI_KEY_ENV, LLM_TIMEOUT_SECONDS, MODEL_NAME
from factcheck.llm import LLMError, Usage, call_llm
from factcheck.retry import failure_message, with_retries

FAKE_KEY = "fake-key-1234567890"

FINISH_TOOL = {
    "name": "finish",
    "description": "Give the final verdict.",
    "parameters_json_schema": {
        "type": "object",
        "properties": {"verdict": {"type": "string"}},
        "required": ["verdict"],
    },
}


class FakeClient:
    """Stands in for genai.Client: returns a prepared response or raises an error."""

    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.sent = None
        self.models = SimpleNamespace(generate_content=self.generate_content)

    def generate_content(self, **kwargs):
        self.sent = kwargs
        if self.error is not None:
            raise self.error
        return self.response


def make_response(parts, prompt_tokens=10, output_tokens=5, thought_tokens=None, with_usage=True):
    usage = None
    if with_usage:
        usage = types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt_tokens,
            candidates_token_count=output_tokens,
            thoughts_token_count=thought_tokens,
        )
    content = types.Content(role="model", parts=parts)
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=content)], usage_metadata=usage
    )


def function_part(name, args):
    return types.Part(function_call=types.FunctionCall(name=name, args=args))


def send(client, usage=None, force_tool=None):
    return call_llm(
        client,
        messages=[llm.user_message("Is the sky blue?")],
        system_prompt="You are a fact checker.",
        tools=[FINISH_TOOL],
        usage=usage or Usage(),
        force_tool=force_tool,
    )


@pytest.fixture(autouse=True)
def fake_key(monkeypatch):
    monkeypatch.setenv(GEMINI_KEY_ENV, FAKE_KEY)


# --- parsing ---


def test_text_answer_is_parsed():
    result = send(FakeClient(make_response([types.Part.from_text(text="Hello")])))
    assert result.text == "Hello"
    assert result.tool_calls == []


def test_tool_call_is_parsed():
    response = make_response([function_part("finish", {"verdict": "TRUE"})])
    result = send(FakeClient(response))
    assert result.tool_calls[0].name == "finish"
    assert result.tool_calls[0].arguments == {"verdict": "TRUE"}


def test_several_tool_calls_keep_order():
    response = make_response(
        [function_part("search", {"query": "a"}), function_part("search", {"query": "b"})]
    )
    result = send(FakeClient(response))
    assert [call.arguments["query"] for call in result.tool_calls] == ["a", "b"]


def test_model_content_is_kept_unchanged():
    part = function_part("finish", {"verdict": "TRUE"})
    part.thought_signature = b"signature"
    response = make_response([part])
    result = send(FakeClient(response))
    assert result.model_content is response.candidates[0].content
    assert result.model_content.parts[0].thought_signature == b"signature"


def test_thought_text_is_not_part_of_the_answer():
    parts = [types.Part(text="thinking...", thought=True), types.Part.from_text(text="Answer")]
    assert send(FakeClient(make_response(parts))).text == "Answer"


@pytest.mark.parametrize(
    "response",
    [
        types.GenerateContentResponse(candidates=[]),
        types.GenerateContentResponse(candidates=[types.Candidate(content=None)]),
        make_response([]),
    ],
)
def test_empty_response_is_an_error(response):
    with pytest.raises(LLMError, match="No valid answer"):
        send(FakeClient(response))


# --- usage counting ---


def test_tokens_are_added_to_usage():
    usage = Usage()
    response = make_response([types.Part.from_text(text="Hi")], 100, 20, thought_tokens=30)
    send(FakeClient(response), usage)
    send(FakeClient(response), usage)
    assert usage == Usage(requests=2, input_tokens=200, output_tokens=100)


def test_missing_usage_metadata_counts_zero_tokens():
    usage = Usage()
    send(FakeClient(make_response([types.Part.from_text(text="Hi")], with_usage=False)), usage)
    assert usage == Usage(requests=1, input_tokens=0, output_tokens=0)


def test_failed_request_is_still_counted():
    usage = Usage()
    with pytest.raises(LLMError):
        send(FakeClient(error=httpx.ConnectError("no network")), usage)
    assert usage.requests == 1
    assert usage.input_tokens == 0


# --- request contents ---


def test_request_contains_model_prompt_and_tools():
    client = FakeClient(make_response([types.Part.from_text(text="Hi")]))
    send(client)
    config = client.sent["config"]
    assert client.sent["model"] == MODEL_NAME
    assert config.system_instruction == "You are a fact checker."
    assert config.tools[0].function_declarations[0].name == "finish"
    assert config.tool_config is None


def test_force_tool_sets_mode_any_with_one_name():
    client = FakeClient(make_response([function_part("finish", {"verdict": "TRUE"})]))
    send(client, force_tool="finish")
    calling = client.sent["config"].tool_config.function_calling_config
    assert calling.mode == types.FunctionCallingConfigMode.ANY
    assert calling.allowed_function_names == ["finish"]


def test_tool_results_message_keeps_every_result_in_order():
    message = llm.tool_results_message(
        [("search", {"results": []}), ("finish", {"error": "invalid"})]
    )
    assert message.role == "user"
    assert [part.function_response.name for part in message.parts] == ["search", "finish"]
    assert message.parts[0].function_response.response == {"results": []}
    assert message.parts[1].function_response.response == {"error": "invalid"}


# --- errors ---


def api_error(error_class, code, message):
    return error_class(code, {"error": {"code": code, "message": message, "status": "X"}})


@pytest.mark.parametrize(
    "error, code, retryable",
    [
        (api_error(errors.ClientError, 429, "rate limit"), 429, True),
        (api_error(errors.ServerError, 503, "overloaded"), 503, True),
        (api_error(errors.ClientError, 400, "bad request"), 400, False),
        (api_error(errors.ClientError, 403, "permission denied"), 403, False),
    ],
)
def test_api_errors_are_classified(error, code, retryable):
    with pytest.raises(LLMError) as caught:
        send(FakeClient(error=error))
    assert caught.value.status_code == code
    assert caught.value.retryable is retryable


def test_api_error_keeps_original_text():
    text = "Quota exceeded for metric: generate_content_free_tier_requests, limit: 500"
    with pytest.raises(LLMError) as caught:
        send(FakeClient(error=api_error(errors.ClientError, 429, text)))
    assert text in caught.value.message


@pytest.mark.parametrize(
    "error", [httpx.ReadTimeout("timed out"), httpx.ConnectError("no network")]
)
def test_network_errors_are_retryable(error):
    with pytest.raises(LLMError) as caught:
        send(FakeClient(error=error))
    assert caught.value.retryable is True
    assert caught.value.status_code is None


def test_api_key_never_appears_in_error_message():
    error = httpx.ConnectError(f"cannot reach https://example.com/?key={FAKE_KEY}")
    with pytest.raises(LLMError) as caught:
        send(FakeClient(error=error))
    assert FAKE_KEY not in caught.value.message
    assert FAKE_KEY not in str(caught.value)
    assert "***" in caught.value.message


def test_api_key_never_appears_in_api_error_message():
    error = api_error(errors.ClientError, 400, f"API key {FAKE_KEY} not valid")
    with pytest.raises(LLMError) as caught:
        send(FakeClient(error=error))
    assert FAKE_KEY not in str(caught.value)


# --- R1: error kinds, daily quota, retry delay ---
# The 429 bodies below follow google.rpc.Status with QuotaFailure and RetryInfo
# details. Gemini's documentation does not show a real 429 body (DECISIONS.md, entry 44).


def quota_429(quota_id=None, retry_delay=None, body_code=429):
    details = []
    if quota_id is not None:
        details.append(
            {
                "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                "violations": [{"quotaMetric": "generate_content_free_tier_requests", "quotaId": quota_id}],
            }
        )
    if retry_delay is not None:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay})
    body = {"error": {"code": body_code, "message": "You exceeded your current quota.", "status": "RESOURCE_EXHAUSTED", "details": details}}
    return errors.ClientError(429, body)


def caught_error(error) -> LLMError:
    with pytest.raises(LLMError) as caught:
        send(FakeClient(error=error))
    return caught.value


def test_daily_quota_is_not_retryable():
    error = caught_error(quota_429("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "33s"))
    assert error.kind == "quota"
    assert error.retryable is False
    assert "Gemini daily request quota is used up" in error.message
    assert "midnight Pacific time" in error.message
    assert "will not help" in error.message
    assert "You exceeded your current quota." in error.message


def test_daily_quota_code_from_the_api_errors_page_is_not_retryable():
    body = {"error": {"code": "quota_exceeded", "message": "You have exceeded your daily quota."}}
    error = caught_error(errors.ClientError(429, body))
    assert error.kind == "quota"
    assert error.retryable is False


def test_per_minute_limit_is_retryable_with_its_delay():
    error = caught_error(quota_429("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "33s"))
    assert error.kind == "quota"
    assert error.retryable is True
    assert error.retry_after == 33.0
    assert "Gemini rate limit reached (HTTP 429)" in error.message
    assert "Waiting a minute should help" in error.message


@pytest.mark.parametrize(
    "delay, seconds", [("33.500s", 33.5), ("0s", 0.0), ("120s", 120.0), ("33", None), ("abc", None), ("-5s", None)]
)
def test_retry_delay_format(delay, seconds):
    assert caught_error(quota_429(retry_delay=delay)).retry_after == seconds


def test_429_without_details_is_treated_as_a_per_minute_limit():
    error = caught_error(api_error(errors.ClientError, 429, "rate limit"))
    assert error.retryable is True
    assert error.retry_after is None


def test_429_with_a_body_that_is_not_a_dict():
    error = caught_error(errors.ClientError(429, "Too Many Requests"))
    assert error.kind == "quota"
    assert error.retryable is True


@pytest.mark.parametrize(
    "error, kind, retryable",
    [
        (api_error(errors.ServerError, 500, "internal"), "service", True),
        (api_error(errors.ServerError, 503, "overloaded"), "service", True),
        (api_error(errors.ClientError, 408, "timeout"), "service", True),
        (api_error(errors.ClientError, 400, "API key not valid"), "config", False),
        (api_error(errors.ClientError, 401, "unauthenticated"), "config", False),
        (api_error(errors.ClientError, 403, "permission denied"), "config", False),
        (api_error(errors.ClientError, 404, "model not found"), "config", False),
    ],
)
def test_api_error_kinds(error, kind, retryable):
    caught = caught_error(error)
    assert caught.kind == kind
    assert caught.retryable is retryable
    assert caught.message.startswith("Gemini ")


def test_client_error_says_waiting_will_not_help():
    message = caught_error(api_error(errors.ClientError, 400, "API key not valid")).message
    assert "Waiting will not help" in message
    assert GEMINI_KEY_ENV in message


@pytest.mark.parametrize(
    "error, text",
    [
        (httpx.ReadTimeout("timed out"), "did not answer within"),
        (httpx2.ReadTimeout("timed out"), "did not answer within"),
        (httpx.ConnectError("refused"), "Could not reach Gemini"),
        (httpx2.ConnectError("refused"), "Could not reach Gemini"),
        (httpx2.ProxyError("proxy refused"), "Could not reach Gemini"),
    ],
)
def test_network_errors_of_both_http_libraries(error, text):
    """google-genai 3.8.0 sends requests with httpx2, whose errors are not httpx errors."""
    caught = caught_error(error)
    assert caught.kind == "network"
    assert caught.retryable is True
    assert text in caught.message
    assert "trying again later may help" in caught.message.lower()


def test_invalid_model_answer_is_a_model_error():
    with pytest.raises(LLMError) as caught:
        send(FakeClient(make_response([])))
    assert caught.value.kind == "model"
    assert caught.value.retryable is False


def test_missing_key_is_a_config_error(monkeypatch):
    monkeypatch.delenv(GEMINI_KEY_ENV)
    with pytest.raises(LLMError) as caught:
        llm.read_api_key()
    assert caught.value.kind == "config"
    assert "Waiting will not help" in caught.value.message


class SequenceClient:
    """Raises the prepared errors in order, then returns the response."""

    def __init__(self, errors_first, response):
        self.answers = list(errors_first) + [response]
        self.models = SimpleNamespace(generate_content=self.generate_content)

    def generate_content(self, **kwargs):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_every_attempt_is_counted_in_usage():
    response = make_response([types.Part.from_text(text="Hi")], 100, 20)
    client = SequenceClient([httpx2.ConnectError("refused"), api_error(errors.ServerError, 503, "busy")], response)
    usage = Usage()
    waits = []
    result = with_retries(lambda: send(client, usage), sleep=waits.append)
    assert result.text == "Hi"
    assert usage == Usage(requests=3, input_tokens=100, output_tokens=20)
    assert waits == [2, 4]


def test_daily_quota_uses_one_request_only():
    client = SequenceClient([quota_429("GenerateRequestsPerDayPerProjectPerModel-FreeTier")], None)
    usage = Usage()
    with pytest.raises(LLMError):
        with_retries(lambda: send(client, usage), sleep=lambda seconds: None)
    assert usage.requests == 1


@pytest.mark.parametrize(
    "error",
    [
        quota_429("GenerateRequestsPerDayPerProjectPerModel-FreeTier"),
        api_error(errors.ClientError, 429, f"limit for key {FAKE_KEY}"),
        api_error(errors.ServerError, 500, f"failed for {FAKE_KEY}"),
        api_error(errors.ClientError, 403, f"key {FAKE_KEY} denied"),
        httpx2.ConnectError(f"https://example.com/?key={FAKE_KEY}"),
        httpx2.ReadTimeout(f"https://example.com/?key={FAKE_KEY}"),
    ],
)
def test_key_never_appears_in_any_error_message(error):
    caught = caught_error(error)
    caught.attempts = 4
    for text in (caught.message, str(caught), failure_message(caught)):
        assert FAKE_KEY not in text


# --- client creation ---


def test_missing_key_gives_clear_error(monkeypatch):
    monkeypatch.setattr(llm, "load_dotenv", lambda: None)  # never read the real .env
    monkeypatch.delenv(GEMINI_KEY_ENV)
    with pytest.raises(LLMError, match=f"{GEMINI_KEY_ENV} is not set"):
        llm.create_client()


def test_create_client_loads_dotenv_and_passes_timeout_in_ms(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "load_dotenv", lambda: calls.append("load_dotenv"))
    monkeypatch.setattr(llm.genai, "Client", lambda **kwargs: kwargs)
    kwargs = llm.create_client()
    assert calls == ["load_dotenv"]
    assert kwargs["api_key"] == FAKE_KEY
    assert kwargs["http_options"].timeout == LLM_TIMEOUT_SECONDS * 1000
