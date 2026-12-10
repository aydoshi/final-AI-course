"""Metrics on six hand-made results. The expected numbers are worked out by hand
in the comments, not computed by the code under test."""

from datetime import datetime, timezone

from evaluation.metrics import compute_metrics, format_report
from evaluation.records import ResultRecord
from evaluation.systems import RunCost


def record(number: int, label: str, verdict: str, fresh: bool | None, cost: RunCost | None) -> ResultRecord:
    return ResultRecord(
        id=f"T{number:02d}",
        claim=f"Claim {number}.",
        label=label,
        fresh=fresh,
        system="fake",
        attempts=1,
        verdict=verdict,
        correct=verdict == label,
        error="failed" if verdict == "ERROR" else None,
        error_kind="network" if verdict == "ERROR" else None,
        cached=False,
        cost=cost,
        quotes=[],
        links=[],
        details={},
        saved_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )


def cost(seconds, requests, input_tokens, output_tokens, searches) -> RunCost:
    return RunCost(
        seconds=seconds,
        llm_requests=requests,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        searches=searches,
        search_credits=searches,
    )


NED = "NOT ENOUGH DATA"
RECORDS = [
    record(1, "TRUE", "TRUE", True, cost(10, 4, 1000, 100, 1)),  # right, fresh
    record(2, "TRUE", NED, False, cost(20, 6, 3000, 300, 3)),  # wrong, older
    record(3, "FALSE", "FALSE", False, None),  # right, older, cost unknown
    record(4, "FALSE", "ERROR", True, cost(30, 2, 500, 0, 0)),  # wrong, fresh
    record(5, NED, NED, False, cost(40, 4, 1500, 200, 2)),  # right, older
    record(6, NED, "TRUE", None, None),  # wrong, fresh unknown, cost unknown
]


def test_accuracy_counts():
    metrics = compute_metrics(RECORDS)
    assert metrics["claims"] == 6
    assert metrics["overall"] == {"correct": 3, "claims": 6}  # records 1, 3, 5
    assert metrics["per_label"] == {
        "TRUE": {"correct": 1, "claims": 2},
        "FALSE": {"correct": 1, "claims": 2},
        NED: {"correct": 1, "claims": 2},
    }


def test_fresh_and_older_claims():
    metrics = compute_metrics(RECORDS)
    assert metrics["fresh"] == {"correct": 1, "claims": 2}  # records 1 and 4
    assert metrics["older"] == {"correct": 2, "claims": 3}  # records 2, 3 and 5
    assert metrics["fresh_unknown"] == 1  # record 6


def test_confusion_matrix_has_an_error_column():
    assert compute_metrics(RECORDS)["confusion"] == {
        "TRUE": {"TRUE": 1, "FALSE": 0, NED: 1, "ERROR": 0},
        "FALSE": {"TRUE": 0, "FALSE": 1, NED: 0, "ERROR": 1},
        NED: {"TRUE": 1, "FALSE": 0, NED: 1, "ERROR": 0},
    }


def test_mean_cost_uses_only_claims_with_a_known_cost():
    # Records 1, 2, 4 and 5: seconds (10+20+30+40)/4 = 25, requests (4+6+2+4)/4 = 4,
    # input (1000+3000+500+1500)/4 = 1500, output (100+300+0+200)/4 = 150, searches (1+3+0+2)/4 = 1.5.
    assert compute_metrics(RECORDS)["cost"] == {
        "claims": 4,
        "mean": {
            "seconds": 25.0,
            "llm_requests": 4.0,
            "input_tokens": 1500.0,
            "output_tokens": 150.0,
            "searches": 1.5,
            "search_credits": 1.5,
        },
    }


def test_no_records():
    metrics = compute_metrics([])
    assert metrics["overall"] == {"correct": 0, "claims": 0}
    assert metrics["cost"] == {"claims": 0, "mean": None}
    assert "Overall accuracy: 0 of 0" in format_report(metrics, "fake")


def test_report_says_fresh_is_not_available_when_no_claim_has_a_fresh_value():
    records = [record(1, "TRUE", "TRUE", None, None), record(2, "FALSE", "TRUE", None, None)]
    report = format_report(compute_metrics(records), "agent")
    assert "Fresh vs older: not available (no fresh column in the claims file)" in report
    assert "Fresh claims:" not in report
    assert "Older claims:" not in report
    assert "Claims with no fresh value" not in report


def test_report_keeps_fresh_lines_when_every_claim_has_a_fresh_value():
    records = [record(1, "TRUE", "TRUE", True, None), record(2, "FALSE", "TRUE", False, None)]
    report = format_report(compute_metrics(records), "agent")
    assert "Fresh claims: 1 of 1 (100.0%)" in report
    assert "Older claims: 0 of 1 (0.0%)" in report
    assert "not available" not in report


def test_report_gives_the_number_of_claims_behind_each_number():
    report = format_report(compute_metrics(RECORDS), "agent")
    assert "System: agent" in report
    assert "Overall accuracy: 3 of 6 (50.0%)" in report
    # Per label: counts only, no percentages (PLAN.md, stage V).
    assert "  TRUE: 1 of 2\n" in report
    assert "  NOT ENOUGH DATA: 1 of 2\n" in report
    assert "Fresh claims: 1 of 2 (50.0%)" in report
    assert "Older claims: 2 of 3 (66.7%)" in report
    assert "Claims with no fresh value: 1" in report
    assert "  FALSE | 0 | 1 | 0 | 1" in report
    assert "over 4 claims with a known cost" in report
    assert "  seconds: 25.0" in report
