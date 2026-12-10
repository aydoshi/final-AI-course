import os
import re
from typing import Any

import httpx
# google-genai 3.8.0 sends requests with httpx2, a fork of httpx that it requires.
# Its exceptions are not httpx exceptions, so both are caught (DECISIONS.md, entry 44).
import httpx2
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ConfigDict

from factcheck.config import GEMINI_KEY_ENV, LLM_TIMEOUT_SECONDS, MODEL_NAME
from factcheck.retry import ServiceError
from factcheck.schemas import ErrorKind

# A protobuf Duration in JSON, as in RetryInfo.retryDelay: "33s" or "33.500s".
DURATION = re.compile(r"(\d+(?:\.\d+)?)s")


class LLMError(ServiceError):
    """A failed Gemini request or an invalid answer. The key is removed from the message."""

    def __init__(
        self,
        message: str,
        kind: ErrorKind,
        status_code: int | None = None,
        retryable: bool = False,
        retry_after: float | None = None,
    ):
        super().__init__(hide_key(message), kind, status_code, retryable, retry_after)


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any]


class LLMResponse(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    tool_calls: list[ToolCall]
    text: str
    input_tokens: int
    output_tokens: int
    # The model's message exactly as received. The agent loop appends it to the
    # history unchanged, so thought signatures inside its parts are kept.
    model_content: types.Content


class Usage(BaseModel):
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


def hide_key(text: str) -> str:
    """Replace the API key value with *** if it appears in the text."""
    key = os.environ.get(GEMINI_KEY_ENV, "")
    if key:
        return text.replace(key, "***")
    return text


def read_api_key() -> str:
    key = os.environ.get(GEMINI_KEY_ENV, "").strip()
    if not key:
        raise LLMError(
            f"Gemini API key is missing: {GEMINI_KEY_ENV} is not set. "
            "Add it to the .env file. Waiting will not help.",
            "config",
        )
    return key


def create_client() -> genai.Client:
    load_dotenv()
    # The SDK expects the timeout in milliseconds.
    options = types.HttpOptions(timeout=LLM_TIMEOUT_SECONDS * 1000)
    return genai.Client(api_key=read_api_key(), http_options=options)


def user_message(text: str) -> types.Content:
    return types.Content(role="user", parts=[types.Part.from_text(text=text)])


def tool_results_message(results: list[tuple[str, dict[str, Any]]]) -> types.Content:
    """One message with a response for every tool call of the model's last reply,
    in the same order as the calls."""
    parts = [
        types.Part.from_function_response(name=name, response=result) for name, result in results
    ]
    return types.Content(role="user", parts=parts)


def build_config(
    system_prompt: str, tools: list[dict[str, Any]], force_tool: str | None
) -> types.GenerateContentConfig:
    """Each tool is a dict with name, description and parameters_json_schema."""
    declarations = [types.FunctionDeclaration(**tool) for tool in tools]
    tool_config = None
    if force_tool is not None:
        # Mode ANY with one allowed name makes the model call exactly this tool.
        tool_config = types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(
                mode="ANY", allowed_function_names=[force_tool]
            )
        )
    return types.GenerateContentConfig(
        system_instruction=system_prompt,
        tools=[types.Tool(function_declarations=declarations)],
        tool_config=tool_config,
    )


def error_body(error: errors.APIError) -> dict[str, Any]:
    """The "error" object of the response body, or {} if there is none."""
    body = error.details
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        return body["error"]
    return {}


def detail_items(body: dict[str, Any], type_name: str) -> list[dict[str, Any]]:
    """The entries of body["details"] of one type, such as google.rpc.RetryInfo."""
    items = body.get("details")
    if not isinstance(items, list):
        return []
    return [
        item
        for item in items
        if isinstance(item, dict) and str(item.get("@type", "")).endswith(type_name)
    ]


def is_daily_quota(body: dict[str, Any]) -> bool:
    """True if the body says that a daily quota is used up (DECISIONS.md, entry 44).

    Gemini's documentation does not describe the 429 body of generateContent, so
    we look for two signs, and treat any other 429 as a per-minute limit.
    """
    if body.get("code") == "quota_exceeded":  # the code in AI Studio's API errors page
        return True
    for failure in detail_items(body, "google.rpc.QuotaFailure"):
        violations = failure.get("violations")
        for violation in violations if isinstance(violations, list) else []:
            if isinstance(violation, dict) and "PerDay" in str(violation.get("quotaId", "")):
                return True
    return False


def retry_delay(body: dict[str, Any]) -> float | None:
    """Seconds from google.rpc.RetryInfo.retryDelay, or None if there is no valid one."""
    for info in detail_items(body, "google.rpc.RetryInfo"):
        match = DURATION.fullmatch(str(info.get("retryDelay", "")))
        if match:
            return float(match.group(1))
    return None


def error_from_api(error: errors.APIError) -> LLMError:
    code = error.code
    api_text = f"Gemini's message: {error.message or error}"
    body = error_body(error)
    if code == 429 and is_daily_quota(body):
        return LLMError(
            "Gemini daily request quota is used up (HTTP 429). It resets at midnight "
            f"Pacific time; waiting a few minutes will not help. {api_text}",
            "quota",
            code,
        )
    if code == 429:
        return LLMError(
            "Gemini rate limit reached (HTTP 429), probably the per-minute limit. "
            f"Waiting a minute should help. {api_text}",
            "quota",
            code,
            retryable=True,
            retry_after=retry_delay(body),
        )
    if isinstance(error, errors.ServerError) or code == 408:
        return LLMError(
            f"Gemini service failed (HTTP {code}). This is usually temporary; "
            f"trying again later may help. {api_text}",
            "service",
            code,
            retryable=True,
        )
    if isinstance(error, errors.ClientError):
        return LLMError(
            f"Gemini refused the request (HTTP {code}). Check {GEMINI_KEY_ENV} and the "
            f"model name in config.py. Waiting will not help. {api_text}",
            "config",
            code,
        )
    return LLMError(f"Gemini API error (HTTP {code}). {api_text}", "service", code)


def parse_response(response: Any) -> LLMResponse:
    if not response.candidates or response.candidates[0].content is None:
        raise LLMError("No valid answer from the model: the response has no content", "model")
    content = response.candidates[0].content
    parts = content.parts or []
    tool_calls = [
        ToolCall(name=part.function_call.name, arguments=part.function_call.args or {})
        for part in parts
        if part.function_call is not None
    ]
    text = "".join(part.text for part in parts if part.text and not part.thought)
    if not tool_calls and not text:
        raise LLMError("No valid answer from the model: no text and no tool call", "model")

    usage = response.usage_metadata
    input_tokens = (usage.prompt_token_count or 0) if usage else 0
    # Thinking tokens are counted as output, because the model generates them.
    output_tokens = 0
    if usage:
        output_tokens = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
    return LLMResponse(
        tool_calls=tool_calls,
        text=text,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        model_content=content,
    )


def call_llm(
    client: genai.Client,
    messages: list[types.Content],
    system_prompt: str,
    tools: list[dict[str, Any]],
    usage: Usage,
    force_tool: str | None = None,
) -> LLMResponse:
    """Send one request, with no retry. Raises LLMError on any failure."""
    config = build_config(system_prompt, tools, force_tool)
    # Counted before sending: a failed request also uses quota.
    usage.requests += 1
    try:
        response = client.models.generate_content(
            model=MODEL_NAME, contents=messages, config=config
        )
    except errors.APIError as error:
        raise error_from_api(error) from error
    # A timeout is also a TransportError, so it is caught first.
    except (httpx.TimeoutException, httpx2.TimeoutException) as error:
        raise LLMError(
            f"Gemini did not answer within {LLM_TIMEOUT_SECONDS} seconds (timed out: {error}). "
            "Trying again later may help.",
            "network",
            retryable=True,
        ) from error
    except (httpx.TransportError, httpx2.TransportError) as error:
        raise LLMError(
            f"Could not reach Gemini: network error ({error}). Check the internet connection "
            "and proxy settings; trying again later may help.",
            "network",
            retryable=True,
        ) from error

    result = parse_response(response)
    usage.input_tokens += result.input_tokens
    usage.output_tokens += result.output_tokens
    return result
