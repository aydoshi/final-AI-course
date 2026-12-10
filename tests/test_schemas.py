import pytest
from pydantic import ValidationError

from factcheck.schemas import CheckResult, Claim, FinishArgs, Quote, Step


def make_quote(url: str = "https://example.com/a") -> Quote:
    return Quote(text="Water boils at 100 C.", url=url, stance="supports")


def make_result(**changes) -> CheckResult:
    fields = {
        "claim": "Water boils at 100 C at sea level.",
        "verdict": "TRUE",
        "explanation": "The page states it.",
        "quotes": [make_quote()],
        "steps": [Step(number=1, action="search", argument="water boiling point")],
    }
    fields.update(changes)
    return CheckResult(**fields)


def test_valid_objects_are_created():
    result = make_result()
    assert result.verdict == "TRUE"
    assert result.quotes[0].stance == "supports"
    assert result.steps[0].action == "search"


def test_claim_text_is_stripped():
    assert Claim(text="  The sky is blue.  ").text == "The sky is blue."


@pytest.mark.parametrize("text", ["", "   "])
def test_empty_claim_is_rejected(text):
    with pytest.raises(ValidationError):
        Claim(text=text)


@pytest.mark.parametrize("field", ["text", "url"])
@pytest.mark.parametrize("value", ["", "   "])
def test_empty_quote_text_or_url_is_rejected(field, value):
    fields = {"text": "Some quote.", "url": "https://example.com", "stance": "supports"}
    fields[field] = value
    with pytest.raises(ValidationError):
        Quote(**fields)


def test_unknown_verdict_is_rejected():
    with pytest.raises(ValidationError):
        make_result(verdict="MOSTLY TRUE")


def test_unknown_proposed_verdict_is_rejected():
    with pytest.raises(ValidationError):
        make_result(proposed_verdict="MAYBE")


def test_unknown_stance_is_rejected():
    with pytest.raises(ValidationError):
        Quote(text="Some quote.", url="https://example.com", stance="neutral")


def test_unknown_action_is_rejected():
    with pytest.raises(ValidationError):
        Step(number=1, action="delete_file")


def test_step_number_starts_at_one():
    with pytest.raises(ValidationError):
        Step(number=0, action="finish")


def test_extra_field_is_rejected():
    with pytest.raises(ValidationError):
        Quote(text="Q.", url="https://example.com", stance="supports", verified=True)


def test_defaults():
    result = make_result()
    assert result.quotes[0].found_on_page is False
    assert result.cached is False
    assert result.proposed_verdict is None
    assert result.error is None


def test_error_verdict_needs_error_message():
    with pytest.raises(ValidationError):
        make_result(verdict="ERROR")
    with pytest.raises(ValidationError):
        make_result(verdict="ERROR", error="   ")


def test_error_verdict_with_message_is_valid():
    result = make_result(verdict="ERROR", error="Gemini quota exceeded", error_kind="quota", quotes=[])
    assert result.error == "Gemini quota exceeded"
    assert result.error_kind == "quota"


def test_real_verdict_with_error_is_rejected():
    with pytest.raises(ValidationError):
        make_result(verdict="TRUE", error="something failed")


# --- error_kind ---


@pytest.mark.parametrize("kind", ["quota", "network", "service", "config", "model"])
def test_every_error_kind_is_valid_with_error(kind):
    assert make_result(verdict="ERROR", error="failed", error_kind=kind).error_kind == kind


def test_error_verdict_needs_error_kind():
    with pytest.raises(ValidationError, match="needs an error_kind"):
        make_result(verdict="ERROR", error="failed")


@pytest.mark.parametrize("verdict", ["TRUE", "FALSE", "NOT ENOUGH DATA"])
def test_real_verdict_with_error_kind_is_rejected(verdict):
    with pytest.raises(ValidationError, match="must not have an error_kind"):
        make_result(verdict=verdict, error_kind="network")


def test_unknown_error_kind_is_rejected():
    with pytest.raises(ValidationError):
        make_result(verdict="ERROR", error="failed", error_kind="timeout")


def test_error_kind_defaults_to_none_and_survives_json():
    assert make_result().error_kind is None
    result = make_result(verdict="ERROR", error="failed", error_kind="network", quotes=[])
    assert CheckResult.model_validate_json(result.model_dump_json()) == result


def test_links_are_unique_and_keep_order():
    quotes = [make_quote("https://b.com"), make_quote("https://a.com"), make_quote("https://b.com")]
    assert make_result(quotes=quotes).links == ["https://b.com", "https://a.com"]


def test_links_are_not_written_to_json():
    assert "links" not in make_result().model_dump()


def test_json_round_trip():
    result = make_result(
        verdict="NOT ENOUGH DATA",
        proposed_verdict="TRUE",
        cached=True,
        steps=[
            Step(number=1, action="search", argument="q", summary="3 results"),
            Step(number=2, action="read_page", argument="https://x.com", error="timeout"),
        ],
    )
    restored = CheckResult.model_validate_json(result.model_dump_json())
    assert restored == result
    assert restored.proposed_verdict == "TRUE"


# --- finish arguments ---

FINISH_QUOTE = {"text": "Water boils at 100 C.", "url": "https://example.com/a", "stance": "supports"}


def test_valid_finish_arguments():
    finish = FinishArgs.model_validate(
        {"verdict": "NOT ENOUGH DATA", "explanation": "No source.", "quotes": [FINISH_QUOTE]}
    )
    assert finish.verdict == "NOT ENOUGH DATA"
    assert finish.quotes[0].stance == "supports"


@pytest.mark.parametrize(
    "changes",
    [
        {"verdict": "ERROR"},
        {"explanation": ""},
        {"quotes": [{**FINISH_QUOTE, "found_on_page": True}]},
        {"quotes": [{**FINISH_QUOTE, "url": " "}]},
        {"confidence": 0.9},
    ],
)
def test_invalid_finish_arguments_are_rejected(changes):
    arguments = {"verdict": "TRUE", "explanation": "Stated.", "quotes": [FINISH_QUOTE], **changes}
    with pytest.raises(ValidationError):
        FinishArgs.model_validate(arguments)
