from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Verdict = Literal["TRUE", "FALSE", "NOT ENOUGH DATA", "ERROR"]

# A string that is not empty after spaces at both ends are removed.
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class StrictModel(BaseModel):
    """Base for all schemas: an unknown field is an error, not silently dropped."""

    model_config = ConfigDict(extra="forbid")


class Claim(StrictModel):
    text: NonEmptyStr


class Quote(StrictModel):
    text: NonEmptyStr
    url: NonEmptyStr
    stance: Literal["supports", "contradicts"]
    # Set only by our quote check (E3), never by the LLM.
    found_on_page: bool = False


class FinishQuote(StrictModel):
    """A quote as the LLM gives it in finish. It has no found_on_page field,
    so the model cannot mark its own quote as found."""

    text: NonEmptyStr
    url: NonEmptyStr
    stance: Literal["supports", "contradicts"]


class FinishArgs(StrictModel):
    """Arguments of the finish tool. ERROR is not a verdict the model may give."""

    verdict: Literal["TRUE", "FALSE", "NOT ENOUGH DATA"]
    explanation: NonEmptyStr
    quotes: list[FinishQuote]


class Step(StrictModel):
    number: int = Field(ge=1)
    action: Literal["search", "read_page", "finish"]
    argument: str = ""  # search query or URL; empty for finish
    summary: str = ""
    error: str | None = None


class CheckResult(StrictModel):
    claim: str
    verdict: Verdict
    # The model's verdict before code downgrades it; None if the model gave none.
    proposed_verdict: Verdict | None = None
    explanation: str = ""
    quotes: list[Quote] = []
    steps: list[Step] = []
    cached: bool = False
    error: str | None = None

    @model_validator(mode="after")
    def check_error_matches_verdict(self) -> "CheckResult":
        """ERROR must explain the failure; a real verdict must not carry an error."""
        if self.verdict == "ERROR" and not (self.error and self.error.strip()):
            raise ValueError("an ERROR result needs an error message")
        if self.verdict != "ERROR" and self.error is not None:
            raise ValueError(f"a {self.verdict} result must not have an error")
        return self

    @property
    def links(self) -> list[str]:
        """Unique quote URLs in first-seen order. Not saved to JSON."""
        return list(dict.fromkeys(quote.url for quote in self.quotes))
