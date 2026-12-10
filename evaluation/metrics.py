"""Metrics of one evaluation run (PLAN.md, stage V). Each number comes with the
number of claims behind it. Pure functions: no files, no printing."""

from typing import Any

from evaluation.records import LABELS, ResultRecord
from evaluation.systems import RunCost

VERDICT_COLUMNS = LABELS + ("ERROR",)
COST_FIELDS = list(RunCost.model_fields)
FRESH_NOT_AVAILABLE = "not available (no fresh column in the claims file)"


def count_correct(records: list[ResultRecord]) -> dict[str, int]:
    return {"correct": sum(record.correct for record in records), "claims": len(records)}


def confusion_matrix(records: list[ResultRecord]) -> dict[str, dict[str, int]]:
    """Rows are labels, columns are the system's verdicts, including ERROR."""
    matrix = {label: {verdict: 0 for verdict in VERDICT_COLUMNS} for label in LABELS}
    for record in records:
        matrix[record.label][record.verdict] += 1
    return matrix


def mean_cost(records: list[ResultRecord]) -> dict[str, Any]:
    """Mean cost per claim, over the claims whose cost is known."""
    costs = [record.cost for record in records if record.cost is not None]
    if not costs:
        return {"claims": 0, "mean": None}
    mean = {
        field: round(sum(getattr(cost, field) for cost in costs) / len(costs), 1)
        for field in COST_FIELDS
    }
    return {"claims": len(costs), "mean": mean}


def compute_metrics(records: list[ResultRecord]) -> dict[str, Any]:
    return {
        "claims": len(records),
        "overall": count_correct(records),
        "per_label": {
            label: count_correct([r for r in records if r.label == label]) for label in LABELS
        },
        "fresh": count_correct([r for r in records if r.fresh is True]),
        "older": count_correct([r for r in records if r.fresh is False]),
        "fresh_unknown": sum(record.fresh is None for record in records),
        "confusion": confusion_matrix(records),
        "cost": mean_cost(records),
    }


def share(counts: dict[str, int], percent: bool = True) -> str:
    """Such as "7 of 10 (70.0%)". Per-verdict results are given as counts only."""
    text = f"{counts['correct']} of {counts['claims']}"
    if percent and counts["claims"]:
        text += f" ({100 * counts['correct'] / counts['claims']:.1f}%)"
    return text


def format_report(metrics: dict[str, Any], system: str) -> str:
    lines = [
        f"System: {system}",
        f"Claims: {metrics['claims']}",
        f"Overall accuracy: {share(metrics['overall'])}",
        "Accuracy per label (counts only):",
    ]
    lines += [f"  {label}: {share(c, percent=False)}" for label, c in metrics["per_label"].items()]
    if metrics["claims"] and metrics["fresh_unknown"] == metrics["claims"]:
        # "0 of 0" would look like a result, so say that there is none.
        lines.append(f"Fresh vs older: {FRESH_NOT_AVAILABLE}")
    else:
        lines.append(f"Fresh claims: {share(metrics['fresh'])}")
        lines.append(f"Older claims: {share(metrics['older'])}")
        if metrics["fresh_unknown"]:
            lines.append(f"Claims with no fresh value: {metrics['fresh_unknown']}")

    lines.append("Confusion matrix (rows: label, columns: verdict):")
    lines.append("  " + " | ".join(["label"] + list(VERDICT_COLUMNS)))
    for label, row in metrics["confusion"].items():
        lines.append("  " + " | ".join([label] + [str(row[v]) for v in VERDICT_COLUMNS]))

    cost = metrics["cost"]
    if cost["mean"] is None:
        lines.append("Cost per claim: not known for any claim")
    else:
        lines.append(f"Mean cost per claim, over {cost['claims']} claims with a known cost:")
        lines += [f"  {field}: {value}" for field, value in cost["mean"].items()]
    return "\n".join(lines)
