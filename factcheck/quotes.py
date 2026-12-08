"""Quote check: does a quote appear on the page the agent read?

This proves only that the quote is on the page. It does not prove that the
quote supports the verdict, that its context is kept, or that the source is right.
"""

import re
import unicodedata

from factcheck.config import MIN_QUOTE_WORDS
from factcheck.schemas import FinishQuote, Quote

# Zero-width space, non-joiner, joiner, word joiner, BOM and soft hyphen.
INVISIBLE_CHARS = {"​": "", "‌": "", "‍": "", "⁠": "", "﻿": "", "­": ""}
QUOTE_CHARS = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"',
}
# Hyphen, non-breaking hyphen, figure dash, en dash, em dash, horizontal bar,
# minus sign, small em dash, small hyphen-minus, fullwidth hyphen-minus.
DASH_CHARS = {
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-",
    "―": "-", "−": "-", "﹘": "-", "﹣": "-", "－": "-",
}
# trafilatura writes table cells as "| a | b |" (DECISIONS.md, entry 41).
TABLE_CHARS = {"|": " "}
CHAR_MAP = str.maketrans({**INVISIBLE_CHARS, **QUOTE_CHARS, **DASH_CHARS, **TABLE_CHARS})

# Footnote markers such as [1], [12] or [a], with any spaces before them.
FOOTNOTE = re.compile(r"\s*\[(?:\d{1,3}|[a-zA-Z])\]")

END_QUOTE_MARKS = "\"'"
END_PUNCTUATION = ".,;:…"  # … is the ellipsis character


def normalize(text: str) -> str:
    """Make a quote and a page comparable. Applied to both."""
    # NFC, not NFKC: NFKC would turn "10²" into "102".
    text = unicodedata.normalize("NFC", text)
    text = text.translate(CHAR_MAP)
    text = FOOTNOTE.sub("", text)
    text = text.casefold()
    # split() with no argument splits on all whitespace, including non-breaking spaces.
    return " ".join(text.split())


def trim_quote(quote: str) -> str:
    """Remove quotation marks from both ends and . , ; : or ellipses from the end.

    A dot at the start is kept: ".5" must not become "5".
    """
    previous = None
    while quote != previous:
        previous = quote
        quote = quote.strip(END_QUOTE_MARKS).rstrip(END_PUNCTUATION).strip()
    return quote


def boundary_pattern(quote: str) -> str:
    """A regex for the quote that cannot start or end inside a word or number.

    The lookarounds belong to the pattern, so re.search skips a bad occurrence
    and still finds a good one later on the page.
    """
    start = ""
    if re.match(r"\w", quote[0]):
        start = r"(?<!\w)"
    if quote[0].isdigit():
        # "5 million" must not match inside "1.5 million", "1,5" or "10-5".
        start += r"(?<!\d[.,])(?<!-)"
    end = ""
    if re.match(r"\w", quote[-1]):
        end = r"(?!\w)"
    if quote[-1].isdigit():
        # "$1" must not match inside "$1.5", "$1,500" or "1-2".
        end += r"(?![.,-]\d)"
    return start + re.escape(quote) + end


def is_quote_on_page(quote: str, page_text: str) -> bool:
    """True if the normalised quote appears in the page text as one continuous piece."""
    quote = trim_quote(normalize(quote))
    # One or two words can be found on almost any page.
    if len(quote.split()) < MIN_QUOTE_WORDS:
        return False
    return re.search(boundary_pattern(quote), normalize(page_text)) is not None


def check_quotes(quotes: list[FinishQuote], page_texts: dict[str, str]) -> list[Quote]:
    """Check each quote only against the page with its own URL. Keeps every quote."""
    checked = []
    for quote in quotes:
        page_text = page_texts.get(quote.url)
        found = page_text is not None and is_quote_on_page(quote.text, page_text)
        checked.append(Quote(text=quote.text, url=quote.url, stance=quote.stance, found_on_page=found))
    return checked
