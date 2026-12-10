import json
from pathlib import Path

import pytest

from evaluation import run_eval
from evaluation.records import LabelledClaim
from evaluation.run_eval import InputError, QuotaStop, load_claims, load_results, run_claims
from evaluation.systems import RunCost, SystemOutput

DEV_CLAIMS = Path(__file__).parent.parent / "evaluation" / "dev_claims.csv"

CLAIMS_CSV = (
    "id,claim,fresh,event_date,added_by,notes\n"
    "T01,Claim one.,yes,2026-05-01,a,\n"
    "T02,Claim two.,no,2020-01-01,a,\n"
    "T03,Claim three.,no,2020-01-01,a,\n"
)
LABELS_CSV = (
    "id,label,source_url,source_quote,notes\n"
    "T01,TRUE,https://example.com,q,\n"
    "T02,FALSE,https://example.com,q,\n"
    "T03,NOT ENOUGH DATA,https://example.com,q,\n"
)


def cost(seconds: float = 1.0, requests: int = 1) -> RunCost:
    return RunCost(
        seconds=seconds, llm_requests=requests, input_tokens=10, output_tokens=1, searches=1, search_credits=1
    )


def verdict(value: str) -> SystemOutput:
    return SystemOutput(verdict=value, cost=cost())


def error(kind: str) -> SystemOutput:
    return SystemOutput(verdict="ERROR", error=f"{kind} failure", error_kind=kind, cost=cost())


class FakeSystem:
    """Returns prepared outputs per claim text, in order, and records every call."""

    def __init__(self, outputs: dict[str, list[SystemOutput]]):
        self.outputs = {claim: list(answers) for claim, answers in outputs.items()}
        self.calls: list[tuple[str, Path]] = []

    def __call__(self, claim: str, cache_dir: Path) -> SystemOutput:
        self.calls.append((claim, cache_dir))
        if not self.outputs.get(claim):
            raise AssertionError(f"unexpected call for {claim!r}")
        return self.outputs[claim].pop(0)

    def claims_called(self) -> list[str]:
        return [claim for claim, _ in self.calls]


def claims() -> list[LabelledClaim]:
    return [
        LabelledClaim(id="T01", claim="Claim one.", label="TRUE", fresh=True),
        LabelledClaim(id="T02", claim="Claim two.", label="FALSE", fresh=False),
        LabelledClaim(id="T03", claim="Claim three.", label="NOT ENOUGH DATA", fresh=False),
    ]


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# --- loading claims and labels ---


def test_claims_and_labels_are_joined_by_id(tmp_path):
    claims_path = write(tmp_path / "claims.csv", CLAIMS_CSV)
    # Labels in another order still join by id.
    lines = LABELS_CSV.splitlines()
    labels_path = write(tmp_path / "labels.csv", "\n".join([lines[0], lines[3], lines[1], lines[2]]) + "\n")

    assert load_claims(claims_path, labels_path) == claims()


def test_dev_claims_file_works_as_its_own_labels_file():
    loaded = load_claims(DEV_CLAIMS, DEV_CLAIMS)
    assert [claim.id for claim in loaded] == [f"dev-{n:02d}" for n in range(1, 11)]
    # dev_claims.csv has a recent column, which is not fresh (DECISIONS.md, entry 47).
    assert {claim.fresh for claim in loaded} == {None}


@pytest.mark.parametrize(
    ("labels", "message"),
    [
        ("id,label\nT01,TRUE\nT02,FALSE\n", "no label for ['T03']"),
        ("id,label\nT01,TRUE\nT02,FALSE\nT03,TRUE\nT04,TRUE\n", "labels for ids not in"),
        ("id,label\nT01,TRUE\nT02,false\nT03,TRUE\n", "T02: label 'false' is not allowed"),
        ("id,label\nT01,TRUE\nT01,TRUE\nT02,FALSE\nT03,TRUE\n", "duplicate ids ['T01']"),
        ("id,verdict\nT01,TRUE\n", "missing columns ['label']"),
    ],
)
def test_bad_labels_file_is_refused(tmp_path, labels, message):
    claims_path = write(tmp_path / "claims.csv", CLAIMS_CSV)
    labels_path = write(tmp_path / "labels.csv", labels)
    with pytest.raises(InputError, match=message.replace("[", r"\[").replace("]", r"\]")):
        load_claims(claims_path, labels_path)


def test_bad_fresh_value_is_refused(tmp_path):
    claims_path = write(tmp_path / "claims.csv", CLAIMS_CSV.replace(",yes,", ",Yes,"))
    labels_path = write(tmp_path / "labels.csv", LABELS_CSV)
    with pytest.raises(InputError, match="fresh 'Yes' must be yes or no"):
        load_claims(claims_path, labels_path)


def test_empty_claim_is_refused(tmp_path):
    claims_path = write(tmp_path / "claims.csv", CLAIMS_CSV.replace("Claim two.", " "))
    labels_path = write(tmp_path / "labels.csv", LABELS_CSV)
    with pytest.raises(InputError, match="T02: the claim is empty"):
        load_claims(claims_path, labels_path)


def test_missing_file_is_refused(tmp_path):
    with pytest.raises(InputError, match="file not found"):
        load_claims(tmp_path / "nope.csv", tmp_path / "nope.csv")


# --- running and saving ---


def test_every_claim_is_saved_as_one_line(tmp_path):
    system = FakeSystem(
        {"Claim one.": [verdict("TRUE")], "Claim two.": [verdict("TRUE")], "Claim three.": [verdict("NOT ENOUGH DATA")]}
    )

    records = run_claims(claims(), "fake", system, tmp_path)

    lines = (tmp_path / run_eval.RESULTS_FILE).read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["id"] for line in lines] == ["T01", "T02", "T03"]
    assert [r.correct for r in records] == [True, False, True]
    assert records[0].label == "TRUE" and records[0].fresh is True and records[0].system == "fake"
    assert all(r.attempts == 1 for r in records)


def test_each_result_is_written_before_the_next_claim_starts(tmp_path):
    results_path = tmp_path / run_eval.RESULTS_FILE
    seen_lines = []

    def system(claim: str, cache_dir: Path) -> SystemOutput:
        seen_lines.append(len(results_path.read_text(encoding="utf-8").splitlines()) if results_path.exists() else 0)
        return verdict("TRUE")

    run_claims(claims(), "fake", system, tmp_path)

    assert seen_lines == [0, 1, 2]


def test_the_system_gets_the_run_cache_not_the_default_cache(tmp_path):
    system = FakeSystem({c.claim: [verdict("TRUE")] for c in claims()})
    run_claims(claims(), "fake", system, tmp_path)
    assert {cache_dir for _, cache_dir in system.calls} == {tmp_path / "cache"}


# --- resume ---


def test_saved_claims_are_skipped_on_resume(tmp_path):
    first = FakeSystem({"Claim one.": [verdict("TRUE")]})
    run_claims(claims()[:1], "fake", first, tmp_path)

    second = FakeSystem({"Claim two.": [verdict("FALSE")], "Claim three.": [verdict("TRUE")]})
    records = run_claims(claims(), "fake", second, tmp_path)

    assert second.claims_called() == ["Claim two.", "Claim three."]
    assert [r.id for r in records] == ["T01", "T02", "T03"]
    assert len(load_results(tmp_path / run_eval.RESULTS_FILE)) == 3


def test_resume_refuses_a_saved_claim_with_another_text(tmp_path):
    run_claims(claims()[:1], "fake", FakeSystem({"Claim one.": [verdict("TRUE")]}), tmp_path)
    changed = [claims()[0].model_copy(update={"claim": "Claim one, changed."})]
    with pytest.raises(InputError, match="T01 is missing or has another text"):
        run_claims(changed, "fake", FakeSystem({}), tmp_path)


def test_broken_results_line_is_reported_not_skipped(tmp_path):
    write(tmp_path / run_eval.RESULTS_FILE, '{"id": "T01", "verd')
    with pytest.raises(InputError, match="line 1: not a valid result"):
        run_claims(claims(), "fake", FakeSystem({}), tmp_path)


# --- quota stop and retry ---


def test_quota_stop_pauses_and_the_run_resumes_later(tmp_path):
    system = FakeSystem({"Claim one.": [verdict("TRUE")], "Claim two.": [error("quota")]})
    with pytest.raises(QuotaStop) as stop:
        run_claims(claims(), "fake", system, tmp_path)

    assert stop.value.claim_id == "T02"
    # A quota stop is not retried, and the stopped claim is not saved.
    assert system.claims_called() == ["Claim one.", "Claim two."]
    assert list(load_results(tmp_path / run_eval.RESULTS_FILE)) == ["T01"]

    later = FakeSystem({"Claim two.": [verdict("FALSE")], "Claim three.": [verdict("TRUE")]})
    records = run_claims(claims(), "fake", later, tmp_path)
    assert later.claims_called() == ["Claim two.", "Claim three."]
    assert [r.verdict for r in records] == ["TRUE", "FALSE", "TRUE"]


def test_other_error_is_retried_once_and_the_retry_result_is_saved(tmp_path):
    system = FakeSystem(
        {
            "Claim one.": [error("network"), verdict("TRUE")],
            "Claim two.": [verdict("FALSE")],
            "Claim three.": [verdict("NOT ENOUGH DATA")],
        }
    )
    records = run_claims(claims(), "fake", system, tmp_path)

    assert system.claims_called() == ["Claim one.", "Claim one.", "Claim two.", "Claim three."]
    first = records[0]
    assert (first.verdict, first.correct, first.attempts, first.error_kind) == ("TRUE", True, 2, None)
    # The cost of both attempts is counted.
    assert first.cost.llm_requests == 2 and first.cost.seconds == 2.0


def test_second_error_is_saved_and_counts_as_wrong(tmp_path):
    system = FakeSystem(
        {
            "Claim one.": [error("network"), error("model")],
            "Claim two.": [verdict("FALSE")],
            "Claim three.": [verdict("NOT ENOUGH DATA")],
        }
    )
    records = run_claims(claims(), "fake", system, tmp_path)

    assert system.claims_called().count("Claim one.") == 2
    first = records[0]
    assert (first.verdict, first.correct, first.attempts, first.error_kind) == ("ERROR", False, 2, "model")
    assert first.error == "model failure"


def test_quota_stop_on_the_retry_also_pauses(tmp_path):
    system = FakeSystem({"Claim one.": [error("service"), error("quota")]})
    with pytest.raises(QuotaStop):
        run_claims(claims(), "fake", system, tmp_path)
    assert load_results(tmp_path / run_eval.RESULTS_FILE) == {}


def test_unknown_cost_of_one_attempt_makes_the_sum_unknown(tmp_path):
    no_cost = SystemOutput(verdict="ERROR", error="x", error_kind="network")
    system = FakeSystem({"Claim one.": [no_cost, verdict("TRUE")]})
    records = run_claims(claims()[:1], "fake", system, tmp_path)
    assert records[0].cost is None


# --- command line ---


@pytest.fixture
def cli_setup(tmp_path, monkeypatch):
    claims_path = write(tmp_path / "claims.csv", CLAIMS_CSV)
    labels_path = write(tmp_path / "labels.csv", LABELS_CSV)
    results_dir = tmp_path / "results"
    monkeypatch.setattr(run_eval, "RESULTS_DIR", results_dir)
    args = ["run", "--claims", str(claims_path), "--labels", str(labels_path), "--system", "fake", "--run-id", "r1"]
    return args, results_dir


def use_system(monkeypatch, system):
    monkeypatch.setattr(run_eval, "SYSTEMS", {"fake": system})


def test_complete_run_prints_and_saves_metrics(cli_setup, monkeypatch, capsys):
    args, results_dir = cli_setup
    use_system(monkeypatch, FakeSystem({"Claim one.": [verdict("TRUE")], "Claim two.": [verdict("TRUE")], "Claim three.": [verdict("NOT ENOUGH DATA")]}))

    assert run_eval.main(args) == run_eval.EXIT_DONE

    out = capsys.readouterr().out
    assert "Overall accuracy: 2 of 3 (66.7%)" in out
    metrics = json.loads((results_dir / "r1" / run_eval.METRICS_FILE).read_text(encoding="utf-8"))
    assert metrics["overall"] == {"correct": 2, "claims": 3}
    run = json.loads((results_dir / "r1" / run_eval.RUN_FILE).read_text(encoding="utf-8"))
    assert run["system"] == "fake" and "snopes.com" in run["excluded_domains"]


def test_run_with_a_fresh_column_gives_no_warning(cli_setup, monkeypatch, capsys):
    args, _ = cli_setup
    use_system(monkeypatch, FakeSystem({"Claim one.": [verdict("TRUE")], "Claim two.": [verdict("FALSE")], "Claim three.": [verdict("NOT ENOUGH DATA")]}))

    assert run_eval.main(args) == run_eval.EXIT_DONE

    captured = capsys.readouterr()
    assert "no fresh column" not in captured.err
    assert "Fresh claims: 1 of 1 (100.0%)" in captured.out
    assert "Older claims: 2 of 2 (100.0%)" in captured.out


def test_run_without_a_fresh_column_warns_and_says_not_available(tmp_path, monkeypatch, capsys):
    # Like dev_claims.csv: a recent column is not read as fresh.
    claims_path = write(tmp_path / "claims.csv", "id,claim,recent\nT01,Claim one.,yes\n")
    labels_path = write(tmp_path / "labels.csv", "id,label\nT01,TRUE\n")
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path / "results")
    use_system(monkeypatch, FakeSystem({"Claim one.": [verdict("TRUE")]}))
    args = ["run", "--claims", str(claims_path), "--labels", str(labels_path), "--system", "fake", "--run-id", "r1"]

    assert run_eval.main(args) == run_eval.EXIT_DONE

    captured = capsys.readouterr()
    assert f"Warning: {claims_path} has no fresh column" in captured.err
    assert "Fresh vs older: not available (no fresh column in the claims file)" in captured.out
    assert "Fresh claims:" not in captured.out
    assert "Older claims:" not in captured.out


def test_quota_stop_exits_with_its_own_code_and_message(cli_setup, monkeypatch, capsys):
    args, _ = cli_setup
    use_system(monkeypatch, FakeSystem({"Claim one.": [verdict("TRUE")], "Claim two.": [error("quota")]}))

    assert run_eval.main(args) == run_eval.EXIT_QUOTA

    err = capsys.readouterr().err
    assert "Paused: quota stop at claim T02" in err
    assert "1 of 3 claims are saved" in err
    assert "Run the same command again" in err


def test_resume_with_another_system_is_refused(cli_setup, monkeypatch, capsys):
    args, _ = cli_setup
    use_system(monkeypatch, FakeSystem({"Claim one.": [error("quota")]}))
    run_eval.main(args)

    monkeypatch.setattr(run_eval, "SYSTEMS", {"fake": FakeSystem({}), "other": FakeSystem({})})
    other = args[:args.index("--system") + 1] + ["other"] + args[args.index("--system") + 2:]
    assert run_eval.main(other) == run_eval.EXIT_BAD_INPUT
    assert "this run used system 'fake'" in capsys.readouterr().err


def test_metrics_command_reads_a_saved_run(cli_setup, monkeypatch, capsys):
    args, _ = cli_setup
    use_system(monkeypatch, FakeSystem({"Claim one.": [verdict("TRUE")], "Claim two.": [error("quota")]}))
    run_eval.main(args)
    capsys.readouterr()

    assert run_eval.main(["metrics", "--run-id", "r1"]) == run_eval.EXIT_DONE
    out = capsys.readouterr().out
    assert "System: fake" in out and "Overall accuracy: 1 of 1 (100.0%)" in out


def test_metrics_of_an_unknown_run_is_an_error(cli_setup, capsys):
    assert run_eval.main(["metrics", "--run-id", "nope"]) == run_eval.EXIT_BAD_INPUT
    assert "no such run" in capsys.readouterr().err


@pytest.mark.parametrize("run_id", ["../up", "a b", "", "x/y"])
def test_unsafe_run_id_is_a_usage_error(cli_setup, run_id):
    args, _ = cli_setup
    args[-1] = run_id
    with pytest.raises(SystemExit) as exit_info:
        run_eval.main(args)
    assert exit_info.value.code == run_eval.EXIT_USAGE
