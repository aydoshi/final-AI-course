import pytest

from factcheck.config import MAX_RETRIES, MAX_RETRY_WAIT_SECONDS, RETRY_WAITS_SECONDS
from factcheck.retry import ServiceError, failure_message, with_retries


def retryable(retry_after=None) -> ServiceError:
    return ServiceError("Gemini rate limit reached.", "quota", 429, retryable=True, retry_after=retry_after)


class FakeOperation:
    """Raises the prepared errors in order, then returns "ok". Counts its calls."""

    def __init__(self, *errors):
        self.errors = list(errors)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


def run(operation):
    waits = []
    return with_retries(operation, sleep=waits.append), waits


def run_failing(operation):
    waits = []
    with pytest.raises(ServiceError) as caught:
        with_retries(operation, sleep=waits.append)
    return caught.value, waits


def test_config_has_one_wait_per_retry():
    assert MAX_RETRIES == 3
    assert RETRY_WAITS_SECONDS == (2, 4, 8)
    assert MAX_RETRY_WAIT_SECONDS == 60


def test_success_at_once_does_not_wait():
    operation = FakeOperation()
    assert run(operation) == ("ok", [])
    assert operation.calls == 1


def test_success_after_one_retry():
    operation = FakeOperation(retryable())
    assert run(operation) == ("ok", [2])
    assert operation.calls == 2


def test_success_after_two_retries():
    operation = FakeOperation(retryable(), retryable())
    assert run(operation) == ("ok", [2, 4])
    assert operation.calls == 3


def test_success_on_the_last_retry():
    operation = FakeOperation(retryable(), retryable(), retryable())
    assert run(operation) == ("ok", [2, 4, 8])
    assert operation.calls == 4


def test_gives_up_after_three_retries():
    errors = [retryable() for _ in range(MAX_RETRIES + 1)]
    operation = FakeOperation(*errors)
    error, waits = run_failing(operation)
    assert operation.calls == MAX_RETRIES + 1
    assert waits == [2, 4, 8]
    assert error is errors[-1]  # the last error, unchanged except for attempts
    assert error.attempts == MAX_RETRIES + 1
    assert failure_message(error) == "Gemini rate limit reached. Gave up after 4 attempts."


@pytest.mark.parametrize(
    "error",
    [
        ServiceError("Gemini API key is missing.", "config"),
        ServiceError("Gemini refused the request (HTTP 401).", "config", 401),
        ServiceError("Gemini refused the request (HTTP 400).", "config", 400),
        ServiceError("Gemini daily request quota is used up.", "quota", 429),
        ServiceError("Tavily usage limit reached (HTTP 432).", "quota", 432),
        ServiceError("No valid answer from the model.", "model"),
    ],
)
def test_error_that_is_not_retryable_is_raised_at_once(error):
    operation = FakeOperation(error)
    raised, waits = run_failing(operation)
    assert raised is error
    assert operation.calls == 1
    assert waits == []
    assert raised.attempts == 1
    assert failure_message(raised) == error.message


def test_delay_from_the_error_is_used():
    operation = FakeOperation(retryable(retry_after=33.5), retryable(retry_after=0))
    assert run(operation) == ("ok", [33.5, 0])


def test_delay_equal_to_the_cap_is_used():
    operation = FakeOperation(retryable(retry_after=MAX_RETRY_WAIT_SECONDS))
    assert run(operation) == ("ok", [MAX_RETRY_WAIT_SECONDS])


def test_delay_over_the_cap_means_no_retry():
    operation = FakeOperation(retryable(retry_after=MAX_RETRY_WAIT_SECONDS + 1))
    error, waits = run_failing(operation)
    assert operation.calls == 1
    assert waits == []
    assert failure_message(error) == (
        "Gemini rate limit reached. Not retried: the service asked to wait 61 seconds, "
        "more than our limit of 60."
    )


def test_delay_over_the_cap_after_a_retry_stops_there():
    operation = FakeOperation(retryable(), retryable(retry_after=3600))
    error, waits = run_failing(operation)
    assert operation.calls == 2
    assert waits == [2]
    assert error.attempts == 2
    assert "Gave up after 2 attempts." in failure_message(error)
    assert "asked to wait 3600 seconds" in failure_message(error)


def test_delays_from_the_error_still_stop_after_three_retries():
    operation = FakeOperation(*[retryable(retry_after=1) for _ in range(MAX_RETRIES + 2)])
    error, waits = run_failing(operation)
    assert operation.calls == MAX_RETRIES + 1
    assert waits == [1, 1, 1]


def test_other_exceptions_are_not_caught():
    operation = FakeOperation(KeyError("bug"))
    waits = []
    with pytest.raises(KeyError):
        with_retries(operation, sleep=waits.append)
    assert operation.calls == 1
    assert waits == []
