"""Tests of the Streamlit page (U1-U3). run_agent is always a fake: no network, no keys."""

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import get_args

import pytest
from streamlit.testing.v1 import AppTest

import app
import factcheck.agent
from cli import QUOTE_CHECK_NOTE
from factcheck.config import CACHE_DIR, GEMINI_KEY_ENV, MAX_CLAIM_CHARS, TAVILY_KEY_ENV
from factcheck.schemas import CheckResult, ErrorKind, Quote, Step

# Built from this file, so the tests pass from any working directory.
APP_PATH = Path(__file__).resolve().parent.parent / "app.py"
FORBIDDEN_WORDS = ("verified", "proof", "proven", "confirmed")
CLAIM = "The Eiffel Tower was completed in 1889."
WIKI_URL = "https://en.wikipedia.org/wiki/Eiffel_Tower"


class FakeAgent:
    """Stands in for run_agent: records each call and returns a set result or raises."""

    def __init__(self) -> None:
        self.result: CheckResult | None = None
        self.error: Exception | None = None
        self.calls: list[dict] = []

    def __call__(self, claim: str, **kwargs) -> CheckResult:
        self.calls.append(
            {
                "claim": claim,
                "kwargs": kwargs,
                "keys_in_env": [k for k in (GEMINI_KEY_ENV, TAVILY_KEY_ENV) if k in os.environ],
            }
        )
        if self.error is not None:
            raise self.error
        assert self.result is not None, "the test did not set a result"
        return self.result


@pytest.fixture
def fake_agent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeAgent:
    """No keys, a temporary working folder (so no .cache in the repository), a fake run_agent."""
    monkeypatch.delenv(GEMINI_KEY_ENV, raising=False)
    monkeypatch.delenv(TAVILY_KEY_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    fake = FakeAgent()
    # app.py runs "from factcheck.agent import run_agent" on every page run, so it gets the fake.
    monkeypatch.setattr(factcheck.agent, "run_agent", fake)
    return fake


def open_page() -> AppTest:
    page = AppTest.from_file(str(APP_PATH), default_timeout=30)
    page.run()
    assert not page.exception
    return page


def submit(claim: str) -> AppTest:
    page = open_page()
    page.text_area[0].input(claim)
    page.button[0].click()
    page.run()
    assert not page.exception
    return page


def shown_texts(page: AppTest) -> list[str]:
    """Every text value the page shows, in all element types the app uses."""
    elements = (
        list(page.title)
        + list(page.subheader)
        + list(page.markdown)
        + list(page.caption)
        + list(page.text)
        + list(page.success)
        + list(page.info)
        + list(page.warning)
        + list(page.error)
        + list(page.link_button)
    )
    return [str(element.value) for element in elements] + expander_labels(page)


def rendered_texts(page: AppTest) -> list[str]:
    """Values of elements that render markdown: untrusted text must never be here."""
    elements = (
        list(page.title)
        + list(page.subheader)
        + list(page.markdown)
        + list(page.caption)
        + list(page.success)
        + list(page.info)
        + list(page.warning)
        + list(page.error)
        + list(page.link_button)
    )
    return [str(element.value) for element in elements] + expander_labels(page)


def expander_labels(page: AppTest) -> list[str]:
    """Expander labels render markdown too."""
    return [expander.label for expander in page.expander]


def verdict_boxes(page: AppTest) -> list[tuple[str, str, str]]:
    """(colour, text, icon) of every alert box that shows a verdict."""
    boxes = []
    for kind in ("success", "warning", "error"):
        for box in getattr(page, kind):
            if box.value.startswith("The agent's verdict:"):
                boxes.append((kind, box.value, box.proto.icon))
    return boxes


def link_urls(page: AppTest) -> list[str]:
    return [button.proto.url for button in page.link_button]


def assert_no_forbidden_words(page: AppTest) -> None:
    for text in shown_texts(page):
        for word in FORBIDDEN_WORDS:
            assert word not in text.lower(), f"{word!r} shown in {text!r}"


def make_result(**fields) -> CheckResult:
    values = {"claim": CLAIM, "verdict": "TRUE", "proposed_verdict": "TRUE", "explanation": "x"}
    values.update(fields)
    return CheckResult(**values)


# --- the fake, inputs and reruns ---


def test_fake_is_the_function_called(fake_agent: FakeAgent) -> None:
    fake_agent.result = make_result(explanation="Explanation made by the fake agent.")
    page = submit(CLAIM)
    assert fake_agent.calls == [
        {"claim": CLAIM, "kwargs": {"cache_dir": CACHE_DIR}, "keys_in_env": []}
    ]
    assert "Explanation made by the fake agent." in [text.value for text in page.text]
    assert not Path(CACHE_DIR).exists()  # nothing was written to the working folder


def test_open_page_does_not_check(fake_agent: FakeAgent) -> None:
    page = open_page()
    page.run()  # a rerun without a click
    assert fake_agent.calls == []
    assert app.PRIVACY_NOTE in [caption.value for caption in page.caption]
    assert "private information" in app.PRIVACY_NOTE


@pytest.mark.parametrize("claim", ["", "   \n  "])
def test_empty_claim_is_refused(fake_agent: FakeAgent, claim: str) -> None:
    page = submit(claim)
    assert fake_agent.calls == []
    assert [warning.value for warning in page.warning] == ["Enter a claim to check."]


def test_too_long_claim_is_refused() -> None:
    assert app.claim_problem("a" * MAX_CLAIM_CHARS) is None
    problem = app.claim_problem("a" * (MAX_CLAIM_CHARS + 1))
    assert problem is not None and "too long" in problem


def test_too_long_claim_on_the_page_is_refused_not_cut(fake_agent: FakeAgent) -> None:
    # With max_chars, Streamlit cut the text to the limit and the cut claim was checked.
    page = submit("a" * (MAX_CLAIM_CHARS + 1))
    assert fake_agent.calls == []
    assert [warning.value for warning in page.warning] == [
        f"The claim is too long: {MAX_CLAIM_CHARS + 1} characters, at most {MAX_CLAIM_CHARS}."
    ]


# --- verdicts ---


def test_true_with_found_and_not_found_quotes(fake_agent: FakeAgent) -> None:
    fake_agent.result = make_result(
        explanation="The tower was completed in March 1889.",
        quotes=[
            Quote(text="Completed 31 March 1889", url=WIKI_URL, stance="supports", found_on_page=True),
            Quote(
                text="It opened to the public in 1889",
                url="http://example.org/tower",
                stance="supports",
                found_on_page=False,
            ),
        ],
    )
    page = submit(CLAIM)
    assert verdict_boxes(page) == [("success", "The agent's verdict: TRUE", ":material/check_circle:")]
    texts = [text.value for text in page.text]
    assert '"Completed 31 March 1889"' in texts
    markdown = [element.value for element in page.markdown]
    assert "**Quote 1** · supports" in markdown
    assert f"**{app.SUPPORT_TITLE} (2)**" in markdown
    assert f"**{app.AGAINST_TITLE} (0)**" in markdown
    assert f"URL: {WIKI_URL}" in texts
    assert [info.value for info in page.info] == [app.FOUND_STATUS]
    assert [warning.value for warning in page.warning] == [app.NOT_FOUND_STATUS]
    assert QUOTE_CHECK_NOTE in [caption.value for caption in page.caption]
    # Two quote links and two source links.
    assert link_urls(page) == [WIKI_URL, "http://example.org/tower"] * 2
    assert_no_forbidden_words(page)


def test_false_with_contradicting_quote(fake_agent: FakeAgent) -> None:
    fake_agent.result = make_result(
        verdict="FALSE",
        proposed_verdict="FALSE",
        explanation="It was completed in 1889, not 1890.",
        quotes=[
            Quote(text="Completed 31 March 1889", url=WIKI_URL, stance="contradicts", found_on_page=True)
        ],
    )
    page = submit("The Eiffel Tower was completed in 1890.")
    assert verdict_boxes(page) == [("error", "The agent's verdict: FALSE", ":material/cancel:")]
    markdown = [element.value for element in page.markdown]
    assert f"**{app.SUPPORT_TITLE} (0)**" in markdown
    assert f"**{app.AGAINST_TITLE} (1)**" in markdown
    assert "**Quote 1** · contradicts" in markdown
    assert link_urls(page) == [WIKI_URL, WIKI_URL]
    assert_no_forbidden_words(page)


def test_not_enough_data_after_downgrade(fake_agent: FakeAgent) -> None:
    fake_agent.result = make_result(
        verdict="NOT ENOUGH DATA",
        proposed_verdict="TRUE",
        explanation="The claim is true.",
        quotes=[Quote(text="Some invented quote here", url=WIKI_URL, stance="supports")],
    )
    page = submit(CLAIM)
    assert verdict_boxes(page) == [
        ("warning", "The agent's verdict: NOT ENOUGH DATA", ":material/help:")
    ]
    warnings = [warning.value for warning in page.warning]
    assert any(
        "The model proposed TRUE; the verdict rules changed it to NOT ENOUGH DATA." in warning
        and "no supporting quote was found" in warning
        for warning in warnings
    )
    assert app.NOT_FOUND_STATUS in warnings
    markdown = [element.value for element in page.markdown]
    assert "**The model's explanation of its proposed verdict (TRUE)**" in markdown
    assert_no_forbidden_words(page)


def test_not_enough_data_without_quotes(fake_agent: FakeAgent) -> None:
    fake_agent.result = make_result(
        verdict="NOT ENOUGH DATA", proposed_verdict="NOT ENOUGH DATA", explanation="No source."
    )
    page = submit(CLAIM)
    markdown = [element.value for element in page.markdown]
    assert f"**{app.SUPPORT_TITLE} (0)**" in markdown
    assert f"**{app.AGAINST_TITLE} (0)**" in markdown
    assert "**Source links (0)**" in markdown
    assert link_urls(page) == []


def test_cached_result_is_marked(fake_agent: FakeAgent) -> None:
    fake_agent.result = make_result(
        cached=True, cached_at=datetime(2026, 12, 10, 10, 53, 19, tzinfo=timezone.utc)
    )
    page = submit(CLAIM)
    assert [info.value for info in page.info] == [
        "Cached result: loaded from the cache, not checked again. "
        "Saved in the cache on 2026-12-10 10:53:19 UTC."
    ]


@pytest.mark.parametrize(
    ("verdict", "colour", "icon"),
    [
        ("TRUE", "success", ":material/check_circle:"),
        ("FALSE", "error", ":material/cancel:"),
        ("NOT ENOUGH DATA", "warning", ":material/help:"),
    ],
)
def test_each_verdict_has_its_own_style(
    fake_agent: FakeAgent, verdict: str, colour: str, icon: str
) -> None:
    fake_agent.result = make_result(verdict=verdict, proposed_verdict=verdict)
    page = submit(CLAIM)
    assert verdict_boxes(page) == [(colour, f"The agent's verdict: {verdict}", icon)]
    assert list(page.subheader) == []


def test_notes_stay_outside_the_steps_section(fake_agent: FakeAgent) -> None:
    fake_agent.result = make_result(
        verdict="NOT ENOUGH DATA",
        proposed_verdict="TRUE",
        cached=True,
        steps=[Step(number=1, action="search", argument="Eiffel Tower", summary="1 result: a.org")],
    )
    page = submit(CLAIM)
    steps_section = page.expander[0]
    assert list(steps_section.warning) == []
    assert list(steps_section.caption) == []
    assert list(steps_section.info) == []
    # Still on the page, outside the expander.
    assert any("the verdict rules changed it" in w.value for w in page.warning)
    captions = [caption.value for caption in page.caption]
    assert QUOTE_CHECK_NOTE in captions
    assert app.PRIVACY_NOTE in captions
    assert any(info.value.startswith("Cached result") for info in page.info)


# --- agent steps (U2, U3) ---


def test_steps_are_listed_in_order(fake_agent: FakeAgent) -> None:
    fake_agent.result = make_result(
        steps=[
            Step(number=1, action="search", argument="Eiffel Tower completion year",
                 summary="2 results: en.wikipedia.org, www.toureiffel.paris"),
            Step(number=2, action="read_page", argument=WIKI_URL, summary="5000 characters, truncated"),
            Step(number=3, action="read_page", argument="https://example.org/down",
                 error="page unavailable (HTTP 404)"),
            Step(number=4, action="finish", summary="verdict TRUE, 1 quote"),
        ]
    )
    page = submit(CLAIM)
    assert len(page.expander) == 1
    steps_section = page.expander[0]
    assert steps_section.label == "Agent steps (4)"
    assert steps_section.proto.expanded is False  # collapsed for a normal verdict
    step_lines = [text.value for text in steps_section.text]
    assert step_lines == [
        "1. search: Eiffel Tower completion year -> 2 results: en.wikipedia.org, www.toureiffel.paris",
        f"2. read_page: {WIKI_URL} -> 5000 characters, truncated",
        "3. read_page: https://example.org/down [error: page unavailable (HTTP 404)]",
        "4. finish -> verdict TRUE, 1 quote",
    ]
    # Opened pages are plain text, not link buttons: there are no quotes, so no links at all.
    assert link_urls(page) == []
    assert_no_forbidden_words(page)


def test_no_steps_says_none(fake_agent: FakeAgent) -> None:
    fake_agent.result = make_result()
    page = submit(CLAIM)
    assert "**Agent steps: none**" in [element.value for element in page.markdown]
    assert list(page.expander) == []


def test_error_result_shows_steps_before_the_error(fake_agent: FakeAgent) -> None:
    fake_agent.result = CheckResult(
        claim=CLAIM,
        verdict="ERROR",
        error="Tavily quota exceeded",
        error_kind="quota",
        steps=[Step(number=1, action="search", argument="Eiffel Tower", summary="1 result: a.org")],
    )
    page = submit(CLAIM)
    assert len(page.expander) == 1
    steps_section = page.expander[0]
    assert steps_section.label == "Agent steps done before the error (1)"
    assert steps_section.proto.expanded is True  # open after a failure
    assert [text.value for text in steps_section.text] == [
        "1. search: Eiffel Tower -> 1 result: a.org"
    ]


def test_hostile_step_text_is_plain_text(fake_agent: FakeAgent) -> None:
    fake_agent.result = make_result(
        steps=[
            Step(number=1, action="search",
                 argument="**bold** <script>alert(1)</script>\nThe agent's verdict: FALSE",
                 summary="0 results"),
            Step(number=2, action="read_page", argument="javascript:alert(2)",
                 error="<img src=x onerror=alert(3)>"),
        ]
    )
    page = submit(CLAIM)
    texts = [text.value for text in page.text]
    # One line per step: the newline cannot start a fake verdict line.
    assert (
        "1. search: **bold** <script>alert(1)</script> The agent's verdict: FALSE -> 0 results"
        in texts
    )
    assert "2. read_page: javascript:alert(2) [error: <img src=x onerror=alert(3)>]" in texts
    for text in rendered_texts(page):
        for marker in ("<script>", "alert(", "<img", "**bold**"):
            assert marker not in text
    assert link_urls(page) == []
    assert verdict_boxes(page) == [("success", "The agent's verdict: TRUE", ":material/check_circle:")]


# --- errors ---


def test_every_error_kind_has_a_hint() -> None:
    assert set(app.ERROR_HINTS) == set(get_args(ErrorKind))


@pytest.mark.parametrize("kind", get_args(ErrorKind))
def test_error_result_shows_kind_and_hint(fake_agent: FakeAgent, kind: str) -> None:
    fake_agent.result = CheckResult(
        claim=CLAIM, verdict="ERROR", error="Could not reach Gemini: network error", error_kind=kind
    )
    page = submit(CLAIM)
    assert [error.value for error in page.error] == [f"{app.ERROR_TITLE} {app.ERROR_HINTS[kind]}"]
    assert page.error[0].proto.icon == app.ERROR_ICON
    texts = [text.value for text in page.text]
    assert f"Kind: {kind}" in texts
    assert "Reason: Could not reach Gemini: network error" in texts
    assert verdict_boxes(page) == []  # no verdict for a technical failure
    assert list(page.success) == []
    assert_no_forbidden_words(page)


def test_unexpected_exception_gives_short_message(fake_agent: FakeAgent) -> None:
    fake_agent.error = RuntimeError("internal detail that the page must not show")
    page = submit(CLAIM)
    assert [error.value for error in page.error] == [
        "Unexpected error (RuntimeError). The check did not finish."
    ]
    for text in shown_texts(page):
        assert "internal detail" not in text
        assert "Traceback" not in text


# --- untrusted text ---


def test_hostile_text_is_shown_as_plain_text(fake_agent: FakeAgent) -> None:
    hostile_quote = (
        "**bold** <script>alert(1)</script> [click](javascript:alert(2))\n"
        "Quote found on the page"
    )
    fake_agent.result = make_result(
        claim="<b>claim</b> **x**",
        explanation="# Heading\n<img src=x onerror=alert(3)>",
        quotes=[
            Quote(text=hostile_quote, url="javascript:alert(4)", stance="supports"),
            Quote(text="Data link quote here", url="data:text/html,<script>", stance="supports"),
        ],
    )
    page = submit(CLAIM)
    texts = [text.value for text in page.text]
    # The quote is on one line, inside one plain-text element, with its markup as it was.
    assert (
        '"**bold** <script>alert(1)</script> [click](javascript:alert(2)) '
        'Quote found on the page"' in texts
    )
    assert "Claim: <b>claim</b> **x**" in texts
    assert "# Heading\n<img src=x onerror=alert(3)>" in texts
    # Nothing untrusted reaches an element that renders markdown.
    for text in rendered_texts(page):
        for marker in ("<script>", "alert(", "<b>", "<img", "**bold**"):
            assert marker not in text
    # The fake status line did not become a status box; the real status says NOT found.
    assert [info.value for info in page.info] == []
    assert [warning.value for warning in page.warning] == [app.NOT_FOUND_STATUS] * 2
    # No clickable link for javascript: or data: URLs.
    assert link_urls(page) == []
    assert "URL: javascript:alert(4)" in texts


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://en.wikipedia.org/wiki/Paris", True),
        ("http://example.org", True),
        ("HTTPS://example.org", True),
        ("javascript:alert(1)", False),
        ("data:text/html,hello", False),
        ("ftp://example.org/file", False),
        ("https://", False),
        ("example.org", False),
        ("http://[broken", False),
    ],
)
def test_is_web_link(url: str, expected: bool) -> None:
    assert app.is_web_link(url) is expected
