"""Data of the evaluation (V3): one claim with its label, and one saved result."""

from datetime import datetime
from typing import Any, Literal

from evaluation.systems import RunCost
from factcheck.schemas import ErrorKind, Quote, StrictModel, Verdict

Label = Literal["TRUE", "FALSE", "NOT ENOUGH DATA"]
LABELS: tuple[Label, ...] = ("TRUE", "FALSE", "NOT ENOUGH DATA")


class LabelledClaim(StrictModel):
    id: str
    claim: str
    label: Label
    # From the claims file's fresh column; None when the file has no such column.
    fresh: bool | None


class ResultRecord(StrictModel):
    """One line of results.jsonl: one claim, one system, the final attempt."""

    id: str
    claim: str
    label: Label
    fresh: bool | None
    system: str
    attempts: int  # 2 when an ERROR was retried
    verdict: Verdict
    correct: bool  # an ERROR is never correct
    error: str | None
    error_kind: ErrorKind | None
    cached: bool
    # Summed over all attempts; None if any attempt's cost is unknown.
    cost: RunCost | None
    quotes: list[Quote]
    links: list[str]
    details: dict[str, Any]
    saved_at: datetime
