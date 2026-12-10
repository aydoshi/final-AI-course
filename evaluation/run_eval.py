"""Evaluation script (V3): run one system on a labelled claims file.

Run from the repository root:

    python -m evaluation.run_eval run --claims CLAIMS.csv --labels LABELS.csv --system agent --run-id ID
    python -m evaluation.run_eval metrics --run-id ID

Each result is saved to evaluation/results/<run id>/results.jsonl as soon as
its claim is done. Running the same command again skips saved claims. A quota
stop pauses the run with exit code 3; any other ERROR is retried once and then
saved, and it counts as a wrong answer (PLAN.md, V3).
"""

import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from evaluation.metrics import compute_metrics, format_report
from evaluation.records import LABELS, LabelledClaim, ResultRecord
from evaluation.systems import FACT_CHECK_DOMAINS, SYSTEMS, RunCost, System, SystemOutput

RESULTS_DIR = Path(__file__).parent / "results"
RESULTS_FILE = "results.jsonl"
RUN_FILE = "run.json"
METRICS_FILE = "metrics.json"
# The evaluation cache lives in the run folder, never in the default .cache.
CACHE_FOLDER = "cache"
RUN_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+")
FRESH_VALUES = {"yes": True, "no": False}

EXIT_DONE = 0
EXIT_BAD_INPUT = 1
EXIT_USAGE = 2
EXIT_QUOTA = 3
EXIT_INTERRUPTED = 130


class InputError(Exception):
    """A problem in the input files or the saved run that a person must fix."""


class QuotaStop(Exception):
    def __init__(self, claim_id: str, message: str) -> None:
        super().__init__(f"{claim_id}: {message}")
        self.claim_id = claim_id


# --- input files ---


def read_csv(path: Path, required: list[str]) -> list[dict[str, str]]:
    try:
        # utf-8-sig also reads files that Excel saved with a byte order mark.
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            rows = list(reader)
            header = reader.fieldnames or []
    except FileNotFoundError:
        raise InputError(f"{path}: file not found") from None
    missing = [column for column in required if column not in header]
    if missing:
        raise InputError(f"{path}: missing columns {missing}")
    ids = [row["id"] for row in rows]
    duplicates = sorted({claim_id for claim_id in ids if ids.count(claim_id) > 1})
    if duplicates:
        raise InputError(f"{path}: duplicate ids {duplicates}")
    return rows


def parse_fresh(row: dict[str, str], path: Path) -> bool | None:
    if "fresh" not in row:
        return None
    if row["fresh"] not in FRESH_VALUES:
        raise InputError(f"{path}: {row['id']}: fresh {row['fresh']!r} must be yes or no")
    return FRESH_VALUES[row["fresh"]]


def load_claims(claims_path: Path, labels_path: Path) -> list[LabelledClaim]:
    """Join claims and labels by id. Every claim needs exactly one label and back."""
    claims = read_csv(claims_path, ["id", "claim"])
    labels = {row["id"]: row["label"] for row in read_csv(labels_path, ["id", "label"])}

    claim_ids = {row["id"] for row in claims}
    no_label = sorted(claim_ids - labels.keys())
    if no_label:
        raise InputError(f"{labels_path}: no label for {no_label}")
    no_claim = sorted(labels.keys() - claim_ids)
    if no_claim:
        raise InputError(f"{labels_path}: labels for ids not in {claims_path}: {no_claim}")
    for claim_id, label in labels.items():
        if label not in LABELS:
            raise InputError(f"{labels_path}: {claim_id}: label {label!r} is not allowed")
    for row in claims:
        if not row["claim"].strip():
            raise InputError(f"{claims_path}: {row['id']}: the claim is empty")

    return [
        LabelledClaim(
            id=row["id"],
            claim=row["claim"],
            label=labels[row["id"]],
            fresh=parse_fresh(row, claims_path),
        )
        for row in claims
    ]


# --- the run folder ---


def check_run_config(run_dir: Path, config: dict[str, str]) -> None:
    """Save the run's settings once; a resumed run must use the same ones."""
    run_file = run_dir / RUN_FILE
    if not run_file.exists():
        run_dir.mkdir(parents=True, exist_ok=True)
        saved = dict(config, started_at=datetime.now(timezone.utc).isoformat())
        saved["excluded_domains"] = list(FACT_CHECK_DOMAINS)
        run_file.write_text(json.dumps(saved, indent=2), encoding="utf-8")
        return
    saved = json.loads(run_file.read_text(encoding="utf-8"))
    for name in ("system", "claims", "labels"):
        same = saved[name] == config[name]
        if name != "system":
            same = Path(saved[name]).resolve() == Path(config[name]).resolve()
        if not same:
            raise InputError(
                f"{run_file}: this run used {name} {saved[name]!r}, not {config[name]!r}. "
                "Use a new run id or the same arguments."
            )


def load_results(path: Path) -> dict[str, ResultRecord]:
    """Saved results by claim id. A broken line is reported, never skipped or removed."""
    if not path.exists():
        return {}
    records: dict[str, ResultRecord] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = ResultRecord.model_validate_json(line)
        except ValidationError as error:
            raise InputError(
                f"{path}, line {number}: not a valid result ({error.error_count()} errors). "
                "Fix or remove this line by hand, then run again."
            ) from None
        if record.id in records:
            raise InputError(f"{path}, line {number}: second result for {record.id}")
        records[record.id] = record
    return records


def append_result(path: Path, record: ResultRecord) -> None:
    """Write one line and push it to disk at once, so a crash loses no finished claim."""
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write(record.model_dump_json() + "\n")
        file.flush()
        os.fsync(file.fileno())


# --- running ---


def add_costs(first: RunCost | None, second: RunCost | None) -> RunCost | None:
    if first is None or second is None:
        return None
    return RunCost(
        **{
            field: getattr(first, field) + getattr(second, field)
            for field in RunCost.model_fields
        }
    )


def evaluate_claim(
    claim: LabelledClaim, system_name: str, system: System, cache_dir: Path
) -> ResultRecord:
    """Run the system once; retry once after an ERROR that is not a quota stop."""
    output = system(claim.claim, cache_dir)
    attempts = 1
    cost = output.cost
    if output.verdict == "ERROR" and output.error_kind != "quota":
        output = system(claim.claim, cache_dir)
        attempts = 2
        cost = add_costs(cost, output.cost)
    if output.verdict == "ERROR" and output.error_kind == "quota":
        raise QuotaStop(claim.id, output.error or "quota used up")
    return make_record(claim, system_name, output, attempts, cost)


def make_record(
    claim: LabelledClaim,
    system_name: str,
    output: SystemOutput,
    attempts: int,
    cost: RunCost | None,
) -> ResultRecord:
    return ResultRecord(
        id=claim.id,
        claim=claim.claim,
        label=claim.label,
        fresh=claim.fresh,
        system=system_name,
        attempts=attempts,
        verdict=output.verdict,
        correct=output.verdict == claim.label,
        error=output.error,
        error_kind=output.error_kind,
        cached=output.cached,
        cost=cost,
        quotes=output.quotes,
        links=output.links,
        details=output.details,
        saved_at=datetime.now(timezone.utc),
    )


def run_claims(
    claims: list[LabelledClaim], system_name: str, system: System, run_dir: Path
) -> list[ResultRecord]:
    """Run every claim that has no saved result. Raises QuotaStop to pause."""
    results_path = run_dir / RESULTS_FILE
    saved = load_results(results_path)
    claim_texts = {claim.id: claim.claim for claim in claims}
    for record in saved.values():
        if claim_texts.get(record.id) != record.claim:
            raise InputError(
                f"{results_path}: saved claim {record.id} is missing or has another text "
                "in the claims file"
            )

    cache_dir = run_dir / CACHE_FOLDER
    for claim in claims:
        if claim.id in saved:
            continue
        print(f"{claim.id}: running {system_name}...", flush=True)
        record = evaluate_claim(claim, system_name, system, cache_dir)
        append_result(results_path, record)
        saved[record.id] = record
        print(f"{claim.id}: {record.verdict} (label {record.label})", flush=True)
    return [saved[claim.id] for claim in claims]


def report(run_dir: Path, records: list[ResultRecord], system_name: str) -> str:
    metrics = compute_metrics(records)
    (run_dir / METRICS_FILE).write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return format_report(metrics, system_name)


# --- command line ---


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate a system on labelled claims (V3).")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run a system; run again to resume")
    run.add_argument("--claims", required=True, help="claims CSV with id and claim columns")
    run.add_argument("--labels", required=True, help="labels CSV with id and label columns")
    run.add_argument("--system", required=True, choices=sorted(SYSTEMS))
    run.add_argument("--run-id", required=True, help="folder name in evaluation/results")
    metrics = commands.add_parser("metrics", help="compute metrics of a saved run")
    metrics.add_argument("--run-id", required=True)
    args = parser.parse_args(argv)
    if not RUN_ID_PATTERN.fullmatch(args.run_id):
        parser.error("--run-id may use only letters, digits, - and _")
    return args


def run_command(args: argparse.Namespace) -> int:
    run_dir = RESULTS_DIR / args.run_id
    claims = load_claims(Path(args.claims), Path(args.labels))
    if all(claim.fresh is None for claim in claims):
        print(
            f"Warning: {args.claims} has no fresh column; "
            "fresh vs older metrics will not be available.",
            file=sys.stderr,
        )
    check_run_config(
        run_dir, {"system": args.system, "claims": args.claims, "labels": args.labels}
    )
    try:
        records = run_claims(claims, args.system, SYSTEMS[args.system], run_dir)
    except QuotaStop as stop:
        done = len(load_results(run_dir / RESULTS_FILE))
        print(
            f"Paused: quota stop at claim {stop}\n"
            f"{done} of {len(claims)} claims are saved in {run_dir}.\n"
            "Run the same command again after the quota resets to continue.",
            file=sys.stderr,
        )
        return EXIT_QUOTA
    print(report(run_dir, records, args.system))
    return EXIT_DONE


def metrics_command(args: argparse.Namespace) -> int:
    run_dir = RESULTS_DIR / args.run_id
    run_file = run_dir / RUN_FILE
    if not run_file.exists():
        raise InputError(f"{run_dir}: no such run")
    system_name = json.loads(run_file.read_text(encoding="utf-8"))["system"]
    records = list(load_results(run_dir / RESULTS_FILE).values())
    print(report(run_dir, records, system_name))
    return EXIT_DONE


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # The Windows console may use cp1252; claims and errors can hold any character.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    try:
        if args.command == "run":
            return run_command(args)
        return metrics_command(args)
    except InputError as error:
        print(f"Error: {error}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except KeyboardInterrupt:
        print("Interrupted. Saved results are kept; run again to resume.", file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
