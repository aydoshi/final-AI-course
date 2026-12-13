"""Streamlit page: streamlit run app.py

It only calls run_agent and shows the result. It contains no agent logic.

Text from web pages and from the model (claim, explanation, quotes, URLs, error
messages) is shown only with st.text, which renders neither markdown nor HTML.
Markdown elements (including alert boxes and expander labels) get only our own
fixed text and Literal values from the schema, such as the verdict and the stance.
"""

import traceback
from urllib.parse import urlparse

import streamlit as st

from cli import (
    QUOTE_CHECK_NOTE,
    WAIT_MESSAGE,
    clean,
    downgrade_reason,
    format_step,
)
from factcheck.agent import run_agent
from factcheck.config import CACHE_DIR, MAX_CLAIM_CHARS
from factcheck.schemas import CheckResult, Quote, Step

PRIVACY_NOTE = (
    "Your claim is sent to Google Gemini and Tavily (free tier). "
    "Do not enter private information."
)
FOUND_STATUS = "Quote found on the page"
NOT_FOUND_STATUS = "Quote NOT found on the page"
SUPPORT_TITLE = "Quotes the agent used as support"
AGAINST_TITLE = "Quotes the agent used against the claim"
# Each verdict gets its own colour and icon. ERROR is red like FALSE, but has another icon and text.
VERDICT_STYLES = {
    "TRUE": (st.success, ":material/check_circle:"),
    "FALSE": (st.error, ":material/cancel:"),
    "NOT ENOUGH DATA": (st.warning, ":material/help:"),
}
ERROR_ICON = ":material/error:"
ERROR_TITLE = "The check failed (ERROR). The agent gave no verdict."
# One hint for every ErrorKind in schemas.py; a test fails if a kind has none.
ERROR_HINTS = {
    "quota": "The free API quota is used up. Try again later.",
    "network": "Could not reach Gemini or Tavily. Check the internet connection and try again.",
    "service": "Gemini or Tavily returned an error or an unexpected answer. Try again in a few minutes.",
    "config": "The app is not set up correctly, for example an API key is missing or invalid.",
    "model": "The model did not give an answer the agent could use. Try again.",
}
WEB_SCHEMES = ("http", "https")


def claim_problem(claim: str) -> str | None:
    """Why the claim cannot be checked, or None if it can."""
    text = claim.strip()
    if not text:
        return "Enter a claim to check."
    if len(text) > MAX_CLAIM_CHARS:
        return f"The claim is too long: {len(text)} characters, at most {MAX_CLAIM_CHARS}."
    return None


def is_web_link(url: str) -> bool:
    """Only http and https links become clickable; javascript:, data: and others do not."""
    try:
        parsed = urlparse(url)
    except ValueError:  # for example "http://[" with a broken IPv6 address
        return False
    return parsed.scheme.lower() in WEB_SCHEMES and bool(parsed.netloc)


def check_claim(claim: str) -> CheckResult | None:
    """Run the agent. An unexpected exception gives a short message, not a stack trace."""
    with st.spinner(WAIT_MESSAGE):
        try:
            return run_agent(claim, cache_dir=CACHE_DIR)
        # Only Exception: KeyboardInterrupt and Streamlit's own stop signals must pass.
        except Exception as error:
            # The full traceback goes to the terminal that runs Streamlit, not to the page.
            traceback.print_exc()
            st.error(f"Unexpected error ({type(error).__name__}). The check did not finish.")
            return None


def show_link(url: str, key: str) -> None:
    st.text(f"URL: {clean(url)}")
    if is_web_link(url):
        # The label is fixed: button labels render markdown, so the URL is never put there.
        st.link_button("Open link", url, key=key)


def show_quote(number: int, quote: Quote) -> None:
    with st.container(border=True):
        # stance is a Literal ("supports" or "contradicts"), so markdown is safe here.
        st.markdown(f"**Quote {number}** · {quote.stance}")
        # Statuses are alert boxes, so a quote shown with st.text cannot look like one.
        if quote.found_on_page:
            st.info(FOUND_STATUS)
        else:
            st.warning(NOT_FOUND_STATUS)
        st.text(f'"{clean(quote.text)}"')
        show_link(quote.url, key=f"quote-link-{number}")


def show_quote_group(title: str, numbered: list[tuple[int, Quote]]) -> None:
    st.markdown(f"**{title} ({len(numbered)})**")
    for number, quote in numbered:
        show_quote(number, quote)


def show_quotes(quotes: list[Quote]) -> None:
    """Quotes split by stance. Numbers follow the agent's order, so link keys stay unique."""
    numbered = list(enumerate(quotes, start=1))
    show_quote_group(SUPPORT_TITLE, [(n, q) for n, q in numbered if q.stance == "supports"])
    show_quote_group(AGAINST_TITLE, [(n, q) for n, q in numbered if q.stance == "contradicts"])
    st.caption(QUOTE_CHECK_NOTE)


def show_source_links(links: list[str]) -> None:
    st.markdown(f"**Source links ({len(links)})**")
    if not links:
        return
    with st.container(border=True):
        for number, url in enumerate(links, start=1):
            show_link(url, key=f"source-link-{number}")


def show_cached_notice(result: CheckResult) -> None:
    message = "Cached result: loaded from the cache, not checked again."
    if result.cached_at is not None:
        message += f" Saved in the cache on {result.cached_at:%Y-%m-%d %H:%M:%S} UTC."
    st.info(message)


def show_steps(steps: list[Step], title: str, expanded: bool) -> None:
    """The searches and page reads in a collapsible section, one plain-text line each.

    Queries and URLs are untrusted, so they go only into st.text, never into a link
    or the expander label.
    """
    if not steps:
        st.markdown(f"**{title}: none**")
        return
    with st.expander(f"{title} ({len(steps)})", expanded=expanded):
        for step in steps:
            st.text(format_step(step).strip())


def show_error(result: CheckResult) -> None:
    st.error(f"{ERROR_TITLE} {ERROR_HINTS[result.error_kind]}", icon=ERROR_ICON)
    st.text(f"Kind: {result.error_kind}")
    st.text(f"Reason: {clean(result.error or '')}")
    # Open by default: after a failure the steps show how far the agent got.
    show_steps(result.steps, "Agent steps done before the error", expanded=True)


def show_verdict(result: CheckResult) -> None:
    # verdict and proposed_verdict are Literal values from the schema, not free text.
    show_box, icon = VERDICT_STYLES[result.verdict]
    show_box(f"The agent's verdict: {result.verdict}", icon=icon)
    explanation_title = "Explanation"
    proposed = result.proposed_verdict
    if proposed is not None and proposed != result.verdict:
        st.warning(
            f"The model proposed {proposed}; the verdict rules changed it to "
            f"{result.verdict}. {downgrade_reason(proposed)}"
        )
        # The explanation may still say that the claim is true or false.
        explanation_title = f"The model's explanation of its proposed verdict ({proposed})"
    st.markdown(f"**{explanation_title}**")
    st.text(clean(result.explanation, keep_newlines=True) or "(none)")

    show_quotes(result.quotes)
    show_source_links(result.links)
    show_steps(result.steps, "Agent steps", expanded=False)


def show_result(result: CheckResult) -> None:
    st.text(f"Claim: {clean(result.claim)}")
    if result.cached:
        show_cached_notice(result)
    if result.verdict == "ERROR":
        show_error(result)
    else:
        show_verdict(result)


def main() -> None:
    st.set_page_config(page_title="FactCheck")
    st.title("FactCheck")
    st.write("Check a factual claim in English against open web sources.")
    st.caption(PRIVACY_NOTE)
    # In a form, typing does not rerun the page: the agent runs only after a click.
    with st.form("check_form"):
        # No max_chars: Streamlit would silently cut a longer claim, and the agent
        # would check a claim the user did not write. claim_problem refuses it instead.
        claim = st.text_area(
            "Claim in English", help=f"At most {MAX_CLAIM_CHARS} characters."
        )
        submitted = st.form_submit_button("Check")
    if not submitted:
        return
    problem = claim_problem(claim or "")
    if problem is not None:
        st.warning(problem)
        return
    result = check_claim(claim)
    if result is not None:
        show_result(result)


# "streamlit run" and AppTest run this file as __main__; "import app" in a test does not.
if __name__ == "__main__":
    main()
