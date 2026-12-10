"""Format check for the test set files (evaluation/LABELING.md).

The claims and each member's labels are in separate files (V2).
These tests read only the file format. They do not check label balance.
"""

import csv
import re
from datetime import date
from pathlib import Path

import pytest

EVALUATION_DIR = Path(__file__).parent.parent / "evaluation"
CLAIMS_FILE = EVALUATION_DIR / "claims_test.csv"
LABEL_FILES = [EVALUATION_DIR / "labels_eldos.csv", EVALUATION_DIR / "labels_aidos.csv"]

CLAIMS_HEADER = ["id", "claim", "fresh", "event_date", "added_by", "notes"]
LABELS_HEADER = ["id", "label", "source_url", "source_quote", "notes"]
LABELS = {"TRUE", "FALSE", "NOT ENOUGH DATA"}
FRESH_VALUES = {"yes", "no"}
ID_PATTERN = re.compile(r"T\d{2}")
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    # utf-8-sig also reads files that Excel saved with a byte order mark.
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        rows = list(reader)
        return reader.fieldnames or [], rows


def is_valid_date(text: str) -> bool:
    if not DATE_PATTERN.fullmatch(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:  # such as 2026-02-30
        return False
    return True


def id_errors(rows: list[dict[str, str]]) -> list[str]:
    errors = []
    seen_ids = set()
    for row in rows:
        claim_id = row["id"]
        if not ID_PATTERN.fullmatch(claim_id):
            errors.append(f"{claim_id!r}: id must look like T01")
        if claim_id in seen_ids:
            errors.append(f"{claim_id!r}: duplicate id")
        seen_ids.add(claim_id)
    return errors


def claims_errors(header: list[str], rows: list[dict[str, str]]) -> list[str]:
    """Return one message per problem in the claims file; empty means valid."""
    if header != CLAIMS_HEADER:
        return [f"header is {header}, expected {CLAIMS_HEADER}"]

    errors = id_errors(rows)
    for row in rows:
        claim_id = row["id"]
        if row["fresh"] not in FRESH_VALUES:
            errors.append(f"{claim_id!r}: fresh {row['fresh']!r} must be yes or no")
        if not is_valid_date(row["event_date"]):
            errors.append(f"{claim_id!r}: event_date {row['event_date']!r} is not YYYY-MM-DD")
    return errors


def labels_errors(
    header: list[str], rows: list[dict[str, str]], claim_ids: set[str]
) -> list[str]:
    """Return one message per problem in a labels file; empty means valid."""
    if header != LABELS_HEADER:
        return [f"header is {header}, expected {LABELS_HEADER}"]

    errors = id_errors(rows)
    for row in rows:
        claim_id = row["id"]
        if claim_id not in claim_ids:
            errors.append(f"{claim_id!r}: id is not in claims_test.csv")
        if row["label"] not in LABELS:
            errors.append(f"{claim_id!r}: label {row['label']!r} is not allowed")
    return errors


def claim_row(**changes: str) -> dict[str, str]:
    row = {
        "id": "T01",
        "claim": "Example claim.",
        "fresh": "no",
        "event_date": "2020-01-31",
        "added_by": "member",
        "notes": "",
    }
    row.update(changes)
    return row


def label_row(**changes: str) -> dict[str, str]:
    row = {
        "id": "T01",
        "label": "TRUE",
        "source_url": "https://example.com/page",
        "source_quote": "Example quote.",
        "notes": "",
    }
    row.update(changes)
    return row


# The real files.


def test_claims_file_has_valid_format() -> None:
    header, rows = read_csv(CLAIMS_FILE)
    assert claims_errors(header, rows) == []


@pytest.mark.parametrize("labels_file", LABEL_FILES, ids=lambda path: path.name)
def test_labels_file_has_valid_format(labels_file: Path) -> None:
    _, claims = read_csv(CLAIMS_FILE)
    claim_ids = {row["id"] for row in claims}
    header, rows = read_csv(labels_file)
    assert labels_errors(header, rows, claim_ids) == []


def test_byte_order_mark_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "claims.csv"
    path.write_text(",".join(CLAIMS_HEADER) + "\n", encoding="utf-8-sig")
    header, rows = read_csv(path)
    assert claims_errors(header, rows) == []


# Claims format.


def test_valid_claim_row_has_no_errors() -> None:
    assert claims_errors(CLAIMS_HEADER, [claim_row()]) == []


def test_wrong_claims_header_is_an_error() -> None:
    old_header = CLAIMS_HEADER + ["label"]
    assert claims_errors(old_header, []) == [
        f"header is {old_header}, expected {CLAIMS_HEADER}"
    ]


def test_unknown_fresh_value_is_an_error() -> None:
    errors = claims_errors(CLAIMS_HEADER, [claim_row(fresh="Yes")])
    assert errors == ["'T01': fresh 'Yes' must be yes or no"]


def test_duplicate_claim_id_is_an_error() -> None:
    errors = claims_errors(CLAIMS_HEADER, [claim_row(), claim_row()])
    assert errors == ["'T01': duplicate id"]


def test_bad_claim_id_is_an_error() -> None:
    for bad_id in ["T1", "t01", "D01", "T001", ""]:
        assert claims_errors(CLAIMS_HEADER, [claim_row(id=bad_id)]) != [], bad_id


def test_bad_dates_are_errors() -> None:
    for bad_date in ["2020-1-31", "31.01.2020", "2020-02-30", "", "2020-01-31 "]:
        rows = [claim_row(event_date=bad_date)]
        assert claims_errors(CLAIMS_HEADER, rows) != [], bad_date


# Labels format.


def test_valid_label_row_has_no_errors() -> None:
    assert labels_errors(LABELS_HEADER, [label_row()], {"T01"}) == []


def test_wrong_labels_header_is_an_error() -> None:
    assert labels_errors(CLAIMS_HEADER, [], {"T01"}) == [
        f"header is {CLAIMS_HEADER}, expected {LABELS_HEADER}"
    ]


def test_unknown_label_is_an_error() -> None:
    errors = labels_errors(LABELS_HEADER, [label_row(label="NED")], {"T01"})
    assert errors == ["'T01': label 'NED' is not allowed"]


def test_label_must_match_case() -> None:
    assert labels_errors(LABELS_HEADER, [label_row(label="true")], {"T01"}) != []


def test_label_for_unknown_claim_is_an_error() -> None:
    errors = labels_errors(LABELS_HEADER, [label_row(id="T02")], {"T01"})
    assert errors == ["'T02': id is not in claims_test.csv"]


def test_duplicate_label_id_is_an_error() -> None:
    errors = labels_errors(LABELS_HEADER, [label_row(), label_row()], {"T01"})
    assert errors == ["'T01': duplicate id"]


def test_bad_label_id_is_an_error() -> None:
    errors = labels_errors(LABELS_HEADER, [label_row(id="t01")], {"t01"})
    assert errors == ["'t01': id must look like T01"]
