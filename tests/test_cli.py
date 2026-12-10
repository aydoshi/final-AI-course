import io
import sys
from datetime import datetime, timezone

import pytest

import cli
from cli import QUOTE_CHECK_NOTE, clean, format_result, main, use_utf8_output
from factcheck.config import CACHE_DIR
from factcheck.schemas import CheckResult, Quote, Step

CLAIM = "The Eiffel Tower was completed in 1889."
URL_A = "https://en.wikipedia.org/wiki/Eiffel_Tower"
URL_B = "https://www.toureiffel.paris/en"


def make_result(**changes) -> CheckResult:
    """A normal TRUE result with one found quote. Fields can be replaced."""
    fields = {
        "claim": CLAIM,
        "verdict": "TRUE",
        "proposed_verdict": "TRUE",
        "explanation": "Wikipedia gives 31 March 1889 as the completion date.",
        "quotes": [
            Quote(text="Completed 31 March 1889", url=URL_A, stance="supports", found_on_page=True)
        ],
        "steps": [
            Step(number=1, action="search", argument="Eiffel Tower completion date",
                 summary="2 results: en.wikipedia.org, www.toureiffel.paris"),
            Step(number=2, action="read_page", argument=URL_A, summary="8000 characters, truncated"),
            Step(number=3, action="finish", summary="verdict TRUE, 1 quote"),
        ],
    }
    fields.update(changes)
    return CheckResult(**fields)


def error_result(**changes) -> CheckResult:
    fields = {
        "claim": CLAIM,
        "verdict": "ERROR",
        "error": "Search error: HTTP 432",
        "error_kind": "quota",
        "steps": [
            Step(number=1, action="search", argument="Eiffel Tower", error="search failed: HTTP 432")
        ],
    }
    fields.update(changes)
    return CheckResult(**fields)


# --- format_result: verdicts ---


@pytest.mark.parametrize("verdict", ["TRUE", "FALSE", "NOT ENOUGH DATA"])
def test_every_verdict_is_printed_with_all_sections(verdict):
    text = format_result(make_result(verdict=verdict, proposed_verdict=verdict))
    assert f"Claim: {CLAIM}" in text
    assert f"The agent's verdict: {verdict}" in text
    assert "Explanation:\nWikipedia gives 31 March 1889" in text
    assert "Quotes the agent used (1):" in text
    assert "as support" not in text
    assert f"Source links:\n  - {URL_A}" in text
    assert "Steps (3):" in text
    assert "proposed" not in text
    assert "Cached" not in text
    assert "ERROR" not in text


def test_sections_come_in_order():
    text = format_result(make_result())
    places = [
        text.index(part)
        for part in ["Claim:", "The agent's verdict:", "Explanation:", "Quotes", "Source links:", "Steps"]
    ]
    assert places == sorted(places)


def test_wording_avoids_words_the_check_cannot_back():
    text = format_result(make_result()).lower()
    for word in ["verified", "proof", "proven", "confirmed"]:
        assert word not in text


# --- format_result: quotes ---


def test_found_and_not_found_quotes():
    quotes = [
        Quote(text="Completed 31 March 1889", url=URL_A, stance="supports", found_on_page=True),
        Quote(text="It was finished in 1890", url=URL_B, stance="contradicts", found_on_page=False),
    ]
    text = format_result(make_result(quotes=quotes))
    assert (
        '  1. "Completed 31 March 1889"\n'
        "     Stance: supports\n"
        f"     URL: {URL_A}\n"
        "     Quote found on the page\n"
        '  2. "It was finished in 1890"\n'
        "     Stance: contradicts\n"
        f"     URL: {URL_B}\n"
        "     Quote NOT found on the page\n"
        f"{QUOTE_CHECK_NOTE}"
    ) in text
    assert f"Source links:\n  - {URL_A}\n  - {URL_B}\n" in text


def test_no_quotes():
    text = format_result(make_result(verdict="NOT ENOUGH DATA", proposed_verdict="NOT ENOUGH DATA", quotes=[]))
    assert "Quotes the agent used: none" in text
    assert QUOTE_CHECK_NOTE in text
    assert "Source links: none" in text


def test_links_are_not_repeated():
    quotes = [
        Quote(text="Completed 31 March 1889", url=URL_A, stance="supports", found_on_page=True),
        Quote(text="Opened on 15 May 1889", url=URL_A, stance="supports", found_on_page=True),
    ]
    text = format_result(make_result(quotes=quotes))
    assert text.count(f"  - {URL_A}") == 1


# --- format_result: special cases ---


def test_downgraded_verdict_shows_both():
    text = format_result(make_result(verdict="NOT ENOUGH DATA", proposed_verdict="TRUE"))
    assert "The agent's verdict: NOT ENOUGH DATA" in text
    assert "The model proposed TRUE; the verdict rules changed it to NOT ENOUGH DATA." in text


def test_downgraded_true_says_why_and_labels_the_explanation():
    text = format_result(make_result(verdict="NOT ENOUGH DATA", proposed_verdict="TRUE"))
    assert (
        "The agent's verdict: NOT ENOUGH DATA\n"
        "The model proposed TRUE; the verdict rules changed it to NOT ENOUGH DATA.\n"
        "Reason: no supporting quote was found on a page the agent read.\n"
        "\n"
        "The model's explanation of its proposed verdict (TRUE):\n"
        "Wikipedia gives 31 March 1889"
    ) in text
    assert "\nExplanation:" not in text


def test_downgraded_false_says_why_and_labels_the_explanation():
    text = format_result(make_result(verdict="NOT ENOUGH DATA", proposed_verdict="FALSE"))
    assert "Reason: no contradicting quote was found on a page the agent read." in text
    assert "The model's explanation of its proposed verdict (FALSE):" in text
    assert "supporting" not in text


@pytest.mark.parametrize("verdict", ["TRUE", "FALSE", "NOT ENOUGH DATA"])
def test_kept_verdict_has_no_reason_and_a_plain_explanation_title(verdict):
    text = format_result(make_result(verdict=verdict, proposed_verdict=verdict))
    assert "Reason:" not in text
    assert "The model's explanation" not in text
    assert "\nExplanation:\n" in text


def test_downgraded_report_avoids_words_the_check_cannot_back():
    text = format_result(make_result(verdict="NOT ENOUGH DATA", proposed_verdict="TRUE")).lower()
    for word in ["verified", "proof", "proven", "confirmed"]:
        assert word not in text


def test_missing_proposed_verdict_is_not_shown():
    text = format_result(make_result(proposed_verdict=None))
    assert "proposed" not in text


def test_cached_result_is_marked():
    assert "Cached result: loaded from the cache" in format_result(make_result(cached=True))
    assert "Cached result" in format_result(error_result(cached=True))


def test_cached_result_says_when_it_was_saved():
    saved = datetime(2026, 12, 10, 9, 5, 7, tzinfo=timezone.utc)
    text = format_result(make_result(cached=True, cached_at=saved))
    assert (
        "Cached result: loaded from the cache, not checked again.\n"
        "Saved in the cache on 2026-12-10 09:05:07 UTC.\n"
    ) in text


def test_fresh_result_has_no_cache_lines():
    assert "cache" not in format_result(make_result()).lower()


def test_step_with_an_error():
    steps = [
        Step(number=1, action="read_page", argument=URL_B, error="HTTP 403"),
        Step(number=2, action="finish", summary="verdict TRUE, 1 quote"),
    ]
    text = format_result(make_result(steps=steps))
    assert f"  1. read_page: {URL_B} [error: HTTP 403]" in text
    assert "  2. finish -> verdict TRUE, 1 quote" in text


def test_empty_explanation():
    assert "Explanation:\n(none)" in format_result(make_result(explanation=""))


# --- format_result: ERROR ---


def test_error_shows_reason_and_steps_but_no_verdict():
    text = format_result(error_result())
    assert "The check failed (ERROR). The agent gave no verdict." in text
    assert "Reason: Search error: HTTP 432" in text
    assert "Steps done before the error (1):" in text
    assert "  1. search: Eiffel Tower [error: search failed: HTTP 432]" in text
    assert "verdict:" not in text
    assert "Quotes" not in text
    assert "Source links" not in text


@pytest.mark.parametrize("kind", ["quota", "network", "service", "config", "model"])
def test_error_kind_is_printed_on_its_own_line_after_the_reason(kind):
    text = format_result(error_result(error_kind=kind))
    assert f"Reason: Search error: HTTP 432\nKind: {kind}\n" in text


def test_verdict_has_no_kind_line():
    assert "Kind:" not in format_result(make_result())


def test_error_before_any_step():
    text = format_result(error_result(steps=[]))
    assert "Steps done before the error: none" in text


# --- clean: untrusted text ---


def test_clean_removes_ansi_codes_and_control_characters():
    text = "\x1b[31mred\x1b[0m \x1b]0;evil title\x07ok\x00\x07\x08\x7f\x9b end"
    assert clean(text) == "red ok end"


def test_clean_line_breaks():
    assert clean("one\r\ntwo\rthree\nfour\tfive") == "one two three four five"
    assert clean("one\r\ntwo\n\nthree", keep_newlines=True) == "one\ntwo\n\nthree"


def test_clean_keeps_unicode():
    text = "Straße — “quoted” 10² café 😀"
    assert clean(text) == text


def test_untrusted_fields_are_cleaned_in_the_report():
    quotes = [
        Quote(
            text="Completed\x1b[2J 1889\nQuote found on the page",
            url=URL_A + "\x1b[0m",
            stance="supports",
            found_on_page=False,
        )
    ]
    steps = [Step(number=1, action="search", argument="q\x1b[1m", summary="s\x07", error="e\x00")]
    result = make_result(
        claim="claim\x1b[31m",
        explanation="Line one.\x1b[31m\nLine two.\x00",
        quotes=quotes,
        steps=steps,
    )
    text = format_result(result)
    assert "\x1b" not in text and "\x00" not in text and "\x07" not in text
    assert "Explanation:\nLine one.\nLine two.\n" in text
    # The newline in the quote cannot fake a status line of its own.
    assert '"Completed 1889 Quote found on the page"' in text
    assert "     Quote NOT found on the page" in text
    assert "  1. search: q -> s [error: e]" in text


def test_error_reason_is_cleaned():
    text = format_result(error_result(error="LLM error: \x1b[31mbad\x1b[0m\nreply"))
    assert "Reason: LLM error: bad reply" in text


# --- Windows output ---


def test_utf8_output_does_not_crash_on_unicode(monkeypatch):
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "stderr", stream)
    use_utf8_output()
    print("Straße — “quoted” → 😀 \ud800")  # \ud800 cannot be encoded at all
    stream.flush()
    assert raw.getvalue().decode("utf-8").startswith("Straße — “quoted” → 😀 ?")


# --- main: exit codes ---


def fake_agent(result: CheckResult, calls: list[str], cache_dirs: list | None = None):
    def run(claim: str, cache_dir=None) -> CheckResult:
        calls.append(claim)
        if cache_dirs is not None:
            cache_dirs.append(cache_dir)
        return result

    return run


@pytest.mark.parametrize("verdict", ["TRUE", "FALSE", "NOT ENOUGH DATA"])
def test_main_returns_0_for_a_verdict(monkeypatch, capsys, verdict):
    calls = []
    monkeypatch.setattr(cli, "run_agent", fake_agent(make_result(verdict=verdict), calls))
    assert main([CLAIM]) == 0
    assert calls == [CLAIM]
    out = capsys.readouterr().out
    assert out.startswith("Checking the claim. This can take about a minute...\n")
    assert f"The agent's verdict: {verdict}" in out


def test_main_uses_the_default_cache(monkeypatch):
    cache_dirs = []
    monkeypatch.setattr(cli, "run_agent", fake_agent(make_result(), [], cache_dirs))
    assert main([CLAIM]) == 0
    assert cache_dirs == [CACHE_DIR]


def test_no_cache_option_turns_the_cache_off(monkeypatch):
    calls, cache_dirs = [], []
    monkeypatch.setattr(cli, "run_agent", fake_agent(make_result(), calls, cache_dirs))
    assert main([CLAIM, "--no-cache"]) == 0
    assert calls == [CLAIM]
    assert cache_dirs == [None]


def test_main_returns_1_for_error(monkeypatch, capsys):
    monkeypatch.setattr(cli, "run_agent", fake_agent(error_result(), []))
    assert main([CLAIM]) == 1
    assert "The check failed (ERROR)" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [[], [""], ["   "], [CLAIM, "extra"], ["--unknown", CLAIM]])
def test_wrong_usage_exits_with_2_without_calling_the_agent(monkeypatch, capsys, argv):
    calls = []
    monkeypatch.setattr(cli, "run_agent", fake_agent(make_result(), calls))
    with pytest.raises(SystemExit) as exit_info:
        main(argv)
    assert exit_info.value.code == 2
    assert calls == []
    assert "usage:" in capsys.readouterr().err


def test_ctrl_c_returns_130_without_traceback(monkeypatch, capsys):
    def interrupted(claim: str, cache_dir=None) -> CheckResult:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "run_agent", interrupted)
    assert main([CLAIM]) == 130
    captured = capsys.readouterr()
    assert "Interrupted" in captured.err
    assert "Traceback" not in captured.err


def test_programming_errors_are_not_hidden(monkeypatch):
    def broken(claim: str, cache_dir=None) -> CheckResult:
        raise KeyError("bug")

    monkeypatch.setattr(cli, "run_agent", broken)
    with pytest.raises(KeyError):
        main([CLAIM])
