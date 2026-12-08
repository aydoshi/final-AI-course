import os
from typing import Any

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ConfigDict

from factcheck.config import GEMINI_KEY_ENV, LLM_TIMEOUT_SECONDS, MODEL_NAME


class LLMError(Exception):
    """A failed LLM request. R1 uses `retryable` to decide whether to try again."""

    def __init__(self, message: str, status_code: int | None = None, retryable: bool = False):
        self.message = hide_key(message)
        self.status_code = status_code
        self.retryable = retryable
        super().__init__(self.message)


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
        raise LLMError(f"{GEMINI_KEY_ENV} is not set")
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


def error_from_api(error: errors.APIError) -> LLMError:
    """Keep the API's own text, so R1 can tell a per-minute limit from a daily quota stop."""
    retryable = error.code == 429 or isinstance(error, errors.ServerError)
    return LLMError(f"Gemini API error {error.code}: {error}", error.code, retryable)


def parse_response(response: Any) -> LLMResponse:
    if not response.candidates or response.candidates[0].content is None:
        raise LLMError("No valid answer from the model: the response has no content")
    content = response.candidates[0].content
    parts = content.parts or []
    tool_calls = [
        ToolCall(name=part.function_call.name, arguments=part.function_call.args or {})
        for part in parts
        if part.function_call is not None
    ]
    text = "".join(part.text for part in parts if part.text and not part.thought)
    if not tool_calls and not text:
        raise LLMError("No valid answer from the model: no text and no tool call")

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
    """Send one request. Raises LLMError on any failure."""
    config = build_config(system_prompt, tools, force_tool)
    # Counted before sending: a failed request also uses quota.
    usage.requests += 1
    try:
        response = client.models.generate_content(
            model=MODEL_NAME, contents=messages, config=config
        )
    except errors.APIError as error:
        raise error_from_api(error) from error
    except httpx.TimeoutException as error:
        raise LLMError(f"Gemini request timed out: {error}", retryable=True) from error
    except httpx.TransportError as error:
        raise LLMError(f"Network error: {error}", retryable=True) from error

    result = parse_response(response)
    usage.input_tokens += result.input_tokens
    usage.output_tokens += result.output_tokens
    return result
