"""Retries of failed Gemini and Tavily requests (R1)."""

import time
from collections.abc import Callable
from typing import TypeVar

from factcheck.config import MAX_RETRIES, MAX_RETRY_WAIT_SECONDS, RETRY_WAITS_SECONDS
from factcheck.schemas import ErrorKind

T = TypeVar("T")


class ServiceError(Exception):
    """A failed request to Gemini or Tavily. LLMError and SearchError extend it.

    kind becomes CheckResult.error_kind. retry_after is the wait in seconds that
    the service asked for, or None. attempts is set by with_retries.
    """

    def __init__(
        self,
        message: str,
        kind: ErrorKind,
        status_code: int | None = None,
        retryable: bool = False,
        retry_after: float | None = None,
    ):
        self.message = message
        self.kind = kind
        self.status_code = status_code
        self.retryable = retryable
        self.retry_after = retry_after
        self.attempts = 1
        super().__init__(message)


def wait_before_retry(error: ServiceError, retries_done: int) -> float | None:
    """Seconds to wait before the next attempt, or None if there is no next attempt."""
    if not error.retryable or retries_done >= MAX_RETRIES:
        return None
    if error.retry_after is None:
        return RETRY_WAITS_SECONDS[retries_done]
    if error.retry_after > MAX_RETRY_WAIT_SECONDS:
        return None
    return error.retry_after


def with_retries(operation: Callable[[], T], sleep: Callable[[float], None] = time.sleep) -> T:
    """Run operation; retry it after a retryable ServiceError, at most MAX_RETRIES times.

    The last error is raised with error.attempts set. Other exceptions are never caught.
    """
    retries_done = 0
    while True:
        try:
            return operation()
        except ServiceError as error:
            wait = wait_before_retry(error, retries_done)
            if wait is None:
                error.attempts = retries_done + 1
                raise
            sleep(wait)
            retries_done += 1


def failure_message(error: ServiceError) -> str:
    """The error's own message, plus what the retries did."""
    message = error.message
    if error.attempts > 1:
        message += f" Gave up after {error.attempts} attempts."
    asked_too_long = error.retry_after is not None and error.retry_after > MAX_RETRY_WAIT_SECONDS
    if error.retryable and asked_too_long:
        message += (
            f" Not retried: the service asked to wait {error.retry_after:g} seconds, "
            f"more than our limit of {MAX_RETRY_WAIT_SECONDS}."
        )
    return message
