"""Command line interface: python cli.py "claim".

It only calls run_agent and prints the result. It contains no agent logic.
"""

import argparse
import io
import re
import sys
import unicodedata

from factcheck.agent import run_agent
from factcheck.config import CACHE_DIR
from factcheck.schemas import CheckResult, Quote, Step

WAIT_MESSAGE = "Checking the claim. This can take about a minute..."
QUOTE_CHECK_NOTE = (
    "Note: the check shows only that a quote is on the page, "
    "not that the quote proves the verdict."
)
INTERRUPTED_MESSAGE = "Interrupted. The check was stopped."
QUOTES_TITLE = "Quotes the agent used"
DOWNGRADE_STANCE = {"TRUE": "supporting", "FALSE": "contradicting"}

EXIT_VERDICT = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130

# ANSI escape codes: CSI sequences such as "\x1b[31m" and OSC sequences such as
# a terminal title "\x1b]0;title\x07". Removed whole, so no "[31m" is left behind.
ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?")


def clean(text: str, keep_newlines: bool = False) -> str:
    """Make untrusted text safe to print: no ANSI codes and no control characters.

    Without keep_newlines, line breaks become spaces, so a quote or URL cannot
    print a fake line such as "Quote found on the page".
    """
    text = ANSI_ESCAPE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    if not keep_newlines:
        text = text.replace("\n", " ")
    # Category Cc: ASCII control characters, DEL and the C1 range (\x80-\x9f).
    return "".join(
        char for char in text if char == "\n" or unicodedata.category(char) != "Cc"
    )


def format_quote(number: int, quote: Quote) -> list[str]:
    status = "Quote found on the page" if quote.found_on_page else "Quote NOT found on the page"
    return [
        f'  {number}. "{clean(quote.text)}"',
        f"     Stance: {clean(quote.stance)}",
        f"     URL: {clean(quote.url)}",
        f"     {status}",
    ]


def format_step(step: Step) -> str:
    line = f"  {step.number}. {step.action}"
    if step.argument:
        line += f": {clean(step.argument)}"
    if step.summary:
        line += f" -> {clean(step.summary)}"
    if step.error:
        line += f" [error: {clean(step.error)}]"
    return line


def format_steps(steps: list[Step], title: str) -> list[str]:
    if not steps:
        return [f"{title}: none"]
    return [f"{title} ({len(steps)}):"] + [format_step(step) for step in steps]


def downgrade_reason(proposed: str) -> str:
    """Why the verdict rules downgraded a proposed TRUE or FALSE."""
    stance = DOWNGRADE_STANCE.get(proposed)
    if stance is None:
        # Not expected: the rules downgrade only TRUE and FALSE.
        return "Reason: the verdict rules do not allow this verdict."
    return f"Reason: no {stance} quote was found on a page the agent read."


def format_result(result: CheckResult) -> str:
    """The whole printed report for one result. A pure function: no printing, no I/O."""
    lines = [f"Claim: {clean(result.claim)}", ""]
    if result.cached:
        lines.append("Cached result: loaded from the cache, not checked again.")
        if result.cached_at is not None:
            lines.append(f"Saved in the cache on {result.cached_at:%Y-%m-%d %H:%M:%S} UTC.")
        lines.append("")

    if result.verdict == "ERROR":
        # An ERROR is a technical failure, never a verdict about the claim.
        lines += [
            "The check failed (ERROR). The agent gave no verdict.",
            f"Reason: {clean(result.error or '')}",
            f"Kind: {result.error_kind}",
            "",
        ]
        lines += format_steps(result.steps, "Steps done before the error")
        return "\n".join(lines)

    lines.append(f"The agent's verdict: {result.verdict}")
    explanation_title = "Explanation:"
    if result.proposed_verdict is not None and result.proposed_verdict != result.verdict:
        lines.append(
            f"The model proposed {result.proposed_verdict}; "
            f"the verdict rules changed it to {result.verdict}."
        )
        lines.append(downgrade_reason(result.proposed_verdict))
        # The explanation may still say that the claim is true or false.
        explanation_title = (
            f"The model's explanation of its proposed verdict ({result.proposed_verdict}):"
        )
    lines += ["", explanation_title, clean(result.explanation, keep_newlines=True) or "(none)", ""]

    if result.quotes:
        lines.append(f"{QUOTES_TITLE} ({len(result.quotes)}):")
        for number, quote in enumerate(result.quotes, start=1):
            lines += format_quote(number, quote)
    else:
        lines.append(f"{QUOTES_TITLE}: none")
    lines += [QUOTE_CHECK_NOTE, ""]

    if result.links:
        lines.append("Source links:")
        lines += [f"  - {clean(url)}" for url in result.links]
    else:
        lines.append("Source links: none")
    lines.append("")

    lines += format_steps(result.steps, "Steps")
    return "\n".join(lines)


def use_utf8_output() -> None:
    """On Windows the console may use cp1252, and printing "—" or "→" would crash."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """The claim and options from the command line. Exits with code 2 on wrong usage."""
    parser = argparse.ArgumentParser(
        description="Check a factual claim in English against open web sources."
    )
    parser.add_argument("claim", help="the claim to check, in quotes")
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="check the claim again: do not read or write the cache",
    )
    args = parser.parse_args(argv)
    if not args.claim.strip():
        parser.error("the claim is empty")
    return args


def main(argv: list[str] | None = None) -> int:
    use_utf8_output()
    args = parse_args(argv)
    try:
        print(WAIT_MESSAGE, flush=True)
        result = run_agent(args.claim, cache_dir=None if args.no_cache else CACHE_DIR)
    except KeyboardInterrupt:
        print(INTERRUPTED_MESSAGE, file=sys.stderr)
        return EXIT_INTERRUPTED
    print(format_result(result))
    return EXIT_ERROR if result.verdict == "ERROR" else EXIT_VERDICT


if __name__ == "__main__":
    sys.exit(main())
