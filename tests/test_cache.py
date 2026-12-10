import json
import re

import pytest

from factcheck import cache
from factcheck.cache import CheckEntry, RunStats
from factcheck.reader import PageResult
from factcheck.schemas import CheckResult, Quote
from factcheck.search import SearchResult

URL = "https://example.com/water"
FINGERPRINT = "f" * 64
RESULTS = [SearchResult(title="Water", url=URL, snippet="Water boils at 100 degrees.")]
RUN = RunStats(
    seconds=12.3,
    gemini_requests=3,
    input_tokens=900,
    output_tokens=80,
    tavily_searches=1,
    tavily_credits=1,
    tavily_searches_without_credit_info=0,
)


def true_result() -> CheckResult:
    quote = Quote(text="Water boils at 100 degrees.", url=URL, stance="supports", found_on_page=True)
    return CheckResult(
        claim="Water boils at 100 degrees.",
        verdict="TRUE",
        proposed_verdict="TRUE",
        explanation="The page says so.",
        quotes=[quote],
    )


def only_file(folder):
    files = [path for path in folder.rglob("*") if path.is_file()]
    assert len(files) == 1
    return files[0]


# --- searches ---


def test_search_miss_then_hit(tmp_path):
    assert cache.load_search(tmp_path, "water boiling point", ()) is None
    cache.save_search(tmp_path, "water boiling point", (), RESULTS)
    assert cache.load_search(tmp_path, "water boiling point", ()) == RESULTS


def test_search_key_collapses_spaces_but_keeps_case(tmp_path):
    cache.save_search(tmp_path, "water boiling point", (), RESULTS)
    assert cache.load_search(tmp_path, "  water \n boiling   point ", ()) == RESULTS
    assert cache.load_search(tmp_path, "Water boiling point", ()) is None


def test_search_key_uses_sorted_excluded_domains(tmp_path):
    cache.save_search(tmp_path, "water", ["snopes.com", "politifact.com"], RESULTS)
    assert cache.load_search(tmp_path, "water", ["politifact.com", "snopes.com"]) == RESULTS
    assert cache.load_search(tmp_path, "water", ["snopes.com"]) is None
    assert cache.load_search(tmp_path, "water", ()) is None


@pytest.mark.parametrize("name, value", [("SEARCH_DEPTH", "advanced"), ("SEARCH_MAX_RESULTS", 10)])
def test_search_key_uses_search_settings(monkeypatch, tmp_path, name, value):
    cache.save_search(tmp_path, "water", (), RESULTS)
    monkeypatch.setattr(cache, name, value)
    assert cache.load_search(tmp_path, "water", ()) is None


def test_empty_search_results_are_saved(tmp_path):
    cache.save_search(tmp_path, "nothing at all", (), [])
    assert cache.load_search(tmp_path, "nothing at all", ()) == []


# --- pages ---


def test_page_miss_then_hit(tmp_path):
    assert cache.load_page(tmp_path, URL) is None
    cache.save_page(tmp_path, PageResult(url=URL, text="Water boils.", truncated=True))
    assert cache.load_page(tmp_path, f"  {URL} ") == PageResult(
        url=URL, text="Water boils.", truncated=True
    )
    assert cache.load_page(tmp_path, URL + "/other") is None


def test_failed_page_cannot_be_saved(tmp_path):
    with pytest.raises(ValueError):
        cache.save_page(tmp_path, PageResult(url=URL, error="HTTP error 404"))
    assert not (tmp_path / "pages").exists()


def test_page_text_cut_to_another_limit_is_not_reused(monkeypatch, tmp_path):
    cache.save_page(tmp_path, PageResult(url=URL, text="Water boils."))
    monkeypatch.setattr(cache, "PAGE_MAX_CHARS", 4000)
    assert cache.load_page(tmp_path, URL) is None


# --- finished checks ---


def test_check_miss_then_hit(tmp_path):
    assert cache.load_check(tmp_path, "Water boils at 100 degrees.", FINGERPRINT) is None
    cache.save_check(tmp_path, "Water boils at 100 degrees.", FINGERPRINT, true_result(), RUN)
    entry = cache.load_check(tmp_path, "Water boils at 100 degrees.", FINGERPRINT)
    assert entry.result == true_result()
    assert entry.run == RUN
    assert entry.created_at.tzinfo is not None


def test_check_key_ignores_case_and_spaces_but_not_words(tmp_path):
    cache.save_check(tmp_path, "Water boils at 100 degrees.", FINGERPRINT, true_result(), RUN)
    assert cache.load_check(tmp_path, " WATER  boils at\t100 degrees. ", FINGERPRINT) is not None
    assert cache.load_check(tmp_path, "Water boils at 90 degrees.", FINGERPRINT) is None


def test_check_with_another_fingerprint_is_a_miss(tmp_path):
    cache.save_check(tmp_path, "Water boils at 100 degrees.", FINGERPRINT, true_result(), RUN)
    assert cache.load_check(tmp_path, "Water boils at 100 degrees.", "e" * 64) is None


def test_error_result_cannot_be_saved(tmp_path):
    error = CheckResult(claim="c", verdict="ERROR", error="Gemini failed.", error_kind="service")
    with pytest.raises(ValueError):
        cache.save_check(tmp_path, "c", FINGERPRINT, error, RUN)
    assert not (tmp_path / "checks").exists()


def test_error_entry_written_by_hand_is_a_miss(tmp_path):
    error = CheckResult(claim="c", verdict="ERROR", error="Gemini failed.", error_kind="service")
    key = cache.check_key("c", FINGERPRINT)
    entry = CheckEntry(key=key, created_at="2026-12-10T10:00:00Z", run=RUN, result=error)
    cache.write_entry(cache.entry_path(tmp_path, cache.CHECKS, key), entry)
    assert cache.load_check(tmp_path, "c", FINGERPRINT) is None


def test_fingerprint_changes_with_any_part():
    parts = {"model": "a", "limits": {"max_pages": 6}}
    assert cache.fingerprint(parts) == cache.fingerprint({"limits": {"max_pages": 6}, "model": "a"})
    assert cache.fingerprint(parts) != cache.fingerprint({"model": "a", "limits": {"max_pages": 5}})


# --- files ---


def test_files_are_named_by_hash_in_subfolders(tmp_path):
    cache.save_search(tmp_path, 'what is "C:\\con"? <a|b>', (), RESULTS)
    cache.save_page(tmp_path, PageResult(url="https://example.com/a?b=c&d=e#f", text="Text."))
    cache.save_check(tmp_path, "Water boils at 100 degrees.", FINGERPRINT, true_result(), RUN)
    for kind in ("searches", "pages", "checks"):
        name = only_file(tmp_path / kind).name
        assert re.fullmatch(r"[0-9a-f]{64}\.json", name)


def test_no_temporary_file_is_left(tmp_path):
    cache.save_search(tmp_path, "water", (), RESULTS)
    cache.save_search(tmp_path, "water", (), [])  # replaces the first entry
    assert only_file(tmp_path / "searches").suffix == ".json"
    assert cache.load_search(tmp_path, "water", ()) == []


def test_permission_error_from_replace_gives_a_warning_and_removes_the_temporary_file(
    monkeypatch, tmp_path
):
    def refuse(source, target):
        raise PermissionError("file is locked")

    monkeypatch.setattr(cache.os, "replace", refuse)
    with pytest.warns(UserWarning) as warned:
        cache.save_search(tmp_path, "water", (), RESULTS)  # does not raise
    message = str(warned[0].message)
    target = cache.entry_path(tmp_path, cache.SEARCHES, cache.search_key("water", ()))
    assert str(target) in message
    assert "file is locked" in message
    assert list((tmp_path / "searches").iterdir()) == []
    assert cache.load_search(tmp_path, "water", ()) is None


def test_folder_that_cannot_be_created_gives_a_warning(tmp_path):
    (tmp_path / "searches").write_text("a file, not a folder", encoding="utf-8")
    with pytest.warns(UserWarning, match="Could not write the cache file"):
        cache.save_search(tmp_path, "water", (), RESULTS)
    assert cache.load_search(tmp_path, "water", ()) is None


def test_failed_temporary_file_gives_a_warning(monkeypatch, tmp_path):
    def no_space(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(cache.tempfile, "NamedTemporaryFile", no_space)
    with pytest.warns(UserWarning, match="No space left on device"):
        cache.save_page(tmp_path, PageResult(url=URL, text="Water boils."))
    assert list((tmp_path / "pages").iterdir()) == []


def test_encoding_bug_is_not_hidden_and_leaves_no_file(monkeypatch, tmp_path):
    def broken_dump(self, **kwargs):
        return "\ud800"  # cannot be encoded as UTF-8

    # A UnicodeEncodeError is a programming error, not OSError, so it is not hidden.
    monkeypatch.setattr(cache.SearchEntry, "model_dump_json", broken_dump)
    with pytest.raises(UnicodeEncodeError):
        cache.save_search(tmp_path, "water", (), RESULTS)
    assert not (tmp_path / "searches").exists()


def test_programming_errors_in_writing_are_not_hidden(monkeypatch, tmp_path):
    def bug(source, target):
        raise TypeError("bug")

    monkeypatch.setattr(cache.os, "replace", bug)
    with pytest.raises(TypeError):
        cache.save_search(tmp_path, "water", (), RESULTS)


# --- source hash ---


def write_sources(folder, texts: dict[str, bytes]) -> list:
    paths = []
    for name, text in texts.items():
        path = folder / name
        path.write_bytes(text)
        paths.append(path)
    return paths


def test_source_hash_ignores_line_endings(tmp_path):
    (tmp_path / "lf").mkdir()
    (tmp_path / "crlf").mkdir()
    lf = write_sources(tmp_path / "lf", {"a.py": b"x = 1\ny = 2\n", "b.py": b"z = 3\n"})
    crlf = write_sources(tmp_path / "crlf", {"a.py": b"x = 1\r\ny = 2\r\n", "b.py": b"z = 3\r\n"})
    assert cache.source_hash(lf) == cache.source_hash(crlf)


def test_source_hash_changes_with_the_text_and_the_file_names(tmp_path):
    first = write_sources(tmp_path, {"a.py": b"x = 1\n", "b.py": b"y = 2\n"})
    before = cache.source_hash(first)
    first[1].write_bytes(b"y = 3\n")
    assert cache.source_hash(first) != before
    renamed = write_sources(tmp_path, {"c.py": b"x = 1\n", "b.py": b"y = 3\n"})
    assert cache.source_hash(renamed) != cache.source_hash(first)


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        b"",
        b"\xff\xfe\x00broken",  # not UTF-8
        b'["a", "list"]',
        b'{"key": {}, "results": "not a list"}',
        b'{"unexpected": true}',
    ],
)
def test_broken_or_wrong_format_file_is_a_miss(tmp_path, content):
    cache.save_search(tmp_path, "water", (), RESULTS)
    cache.save_page(tmp_path, PageResult(url=URL, text="Water boils."))
    cache.save_check(tmp_path, "Water boils at 100 degrees.", FINGERPRINT, true_result(), RUN)
    for kind in ("searches", "pages", "checks"):
        only_file(tmp_path / kind).write_bytes(content)
    assert cache.load_search(tmp_path, "water", ()) is None
    assert cache.load_page(tmp_path, URL) is None
    assert cache.load_check(tmp_path, "Water boils at 100 degrees.", FINGERPRINT) is None


def test_entry_with_another_key_is_a_miss(tmp_path):
    cache.save_search(tmp_path, "water", (), RESULTS)
    path = only_file(tmp_path / "searches")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["key"]["query"] = "something else"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert cache.load_search(tmp_path, "water", ()) is None


def test_broken_file_can_be_replaced_by_a_new_save(tmp_path):
    cache.save_search(tmp_path, "water", (), RESULTS)
    only_file(tmp_path / "searches").write_text("{broken", encoding="utf-8")
    cache.save_search(tmp_path, "water", (), RESULTS)
    assert cache.load_search(tmp_path, "water", ()) == RESULTS
