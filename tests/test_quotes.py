import pytest

from factcheck.config import MIN_QUOTE_WORDS
from factcheck.quotes import check_quotes, is_quote_on_page, normalize, trim_quote
from factcheck.schemas import FinishQuote

PAGE = (
    "Globally in 2024, there were an estimated 282 million malaria cases and "
    "610 000 malaria deaths in 80 countries. The tower is not open at night."
)

# --- normalize ---


def test_nfc_joins_letter_and_accent():
    assert normalize("café") == normalize("café")


def test_nfc_keeps_superscripts():
    # NFKC would turn "10²" into "102".
    assert normalize("10² metres") == "10² metres"


def test_zero_width_characters_bom_and_soft_hyphen_are_removed():
    assert normalize("﻿mal­aria​ de‌‍⁠aths") == "malaria deaths"


def test_curly_quotes_become_straight():
    assert normalize("“It’s” ‘ok’ „quote‟") == "\"it's\" 'ok' \"quote\""


@pytest.mark.parametrize("dash", ["‐", "‑", "‒", "–", "—", "―", "−"])
def test_dashes_and_minus_become_hyphen(dash):
    assert normalize(f"1887{dash}1889") == "1887-1889"


def test_table_separator_becomes_space():
    assert normalize("| Completed | 31 March 1889 |") == "completed 31 march 1889"


@pytest.mark.parametrize("marker", ["[1]", "[12]", "[a]", " [3]", "  [b]"])
def test_footnote_markers_are_removed(marker):
    assert normalize(f"completed in 1889{marker} for the fair") == "completed in 1889 for the fair"


def test_casefold_and_whitespace_collapse():
    text = "Straße  IN Paris\n\tand Berlin "
    assert normalize(text) == "strasse in paris and berlin"


# --- trim_quote ---


@pytest.mark.parametrize(
    "raw, trimmed",
    [
        ('"the tower was built."', "the tower was built"),
        ("'the tower was built',", "the tower was built"),
        ("the tower was built...", "the tower was built"),
        ("the tower was built…", "the tower was built"),
        ("the tower was built;:", "the tower was built"),
        ('the tower was built."', "the tower was built"),
        (".5 million people", ".5 million people"),
        ("...and then it fell", "...and then it fell"),
    ],
)
def test_trim_quote(raw, trimmed):
    assert trim_quote(raw) == trimmed


# --- is_quote_on_page: real and wrong quotes ---


def test_exact_quote_is_found():
    assert is_quote_on_page("610 000 malaria deaths in 80 countries.", PAGE)


def test_quote_with_different_case_quotes_and_spaces_is_found():
    page = "He said: “The tower’s height is 330 metres.”"
    assert is_quote_on_page('"the tower\'s height  is 330 metres"', page)


def test_real_table_row_case():
    page = "| Completed | 31 March 1889[1] | \n| Opening |"
    assert is_quote_on_page("Completed 31 March 1889[1]", page)


def test_invented_quote_is_not_found():
    assert not is_quote_on_page("Malaria was eradicated worldwide in 2024.", PAGE)


def test_one_changed_number_is_not_found():
    assert not is_quote_on_page("282 million malaria cases and 620 000 malaria deaths", PAGE)


def test_missing_not_is_not_found():
    assert not is_quote_on_page("The tower is open at night.", PAGE)


def test_joined_parts_are_not_found():
    assert not is_quote_on_page("Globally in 2024, there were 610 000 malaria deaths", PAGE)
    assert not is_quote_on_page("Globally in 2024 ... 610 000 malaria deaths", PAGE)


@pytest.mark.parametrize(
    "quote, page",
    [
        ("10 000 malaria deaths", "There were 610 000 malaria deaths."),
        ("5 million people died", "About 1.5 million people died."),
        ("the cost was $1", "In the end the cost was $1.5 billion."),
    ],
)
def test_quote_must_not_start_or_end_inside_a_number(quote, page):
    assert not is_quote_on_page(quote, page)


@pytest.mark.parametrize(
    "quote, page, expected",
    [
        ("tower was built in 1889", "The tower was built in 1889.", True),
        ("own was built here", "The town was built here.", False),  # starts inside "town"
        ("the town was buil", "The town was built here.", False),  # ends inside "built"
        ("the cost was $1", "the cost was $1,500 in total", False),
        ("1889 the tower opened", "From 1887-1889 the tower opened", False),
        ("the tower opened in 1889", "the tower opened in 1889, after two years", True),
    ],
)
def test_word_and_number_boundaries(quote, page, expected):
    assert is_quote_on_page(quote, page) is expected


@pytest.mark.parametrize(
    "quote, page, expected",
    [
        # A dash after the number with no digit after it is ordinary punctuation.
        ("the tower was built in 1889", "the tower was built in 1889—two years later", True),
        ("the tower was built in 1889", "the tower was built in 1889 — two years later", True),
        ("the tower was built in 1889", "the tower was built in 1889-two years later", True),
        # A digit after the dash means a range: the quote ends inside it.
        ("the tower was built in 1887", "the tower was built in 1887-1889", False),
        ("the tower was built in 1887", "the tower was built in 1887–1889", False),
        ("the tower was built in 1887", "the tower was built in 1887—1889", False),
        # At the start any dash before the number rejects the match.
        ("1889 the tower opened", "From 1887–1889 the tower opened", False),
        ("1889 the tower opened", "From 1887—1889 the tower opened", False),
        ("5 degrees at night", "It was -5 degrees at night", False),
    ],
)
def test_dash_next_to_a_number(quote, page, expected):
    assert is_quote_on_page(quote, page) is expected


def test_bad_first_occurrence_does_not_hide_a_good_later_one():
    page = "In total 610 000 malaria deaths were counted. Later, 10 000 malaria deaths were added."
    assert is_quote_on_page("10 000 malaria deaths", page)


def test_regex_special_characters_are_literal():
    page = "The budget (in 2024) was $5 million + taxes? Yes."
    assert is_quote_on_page("budget (in 2024) was $5 million + taxes?", page)
    assert not is_quote_on_page("budget (in 2024) was $5 millions + taxes?", page)


def test_quote_shorter_than_the_minimum_is_rejected():
    assert MIN_QUOTE_WORDS == 3
    assert not is_quote_on_page("malaria deaths", PAGE)
    assert is_quote_on_page("610 000 malaria", PAGE)  # three words


def test_footnotes_do_not_count_as_words():
    assert not is_quote_on_page("malaria [1] deaths [2]", "malaria [1] deaths [2] here")


@pytest.mark.parametrize("quote", ["", "   ", "...", '"."', "…", "[1]"])
def test_only_punctuation_is_rejected(quote):
    assert not is_quote_on_page(quote, PAGE + " ... [1]")


# --- check_quotes ---

URL_A = "https://example.com/a"
URL_B = "https://example.com/b"


def quote(text: str, url: str, stance: str = "supports") -> FinishQuote:
    return FinishQuote(text=text, url=url, stance=stance)


def test_check_quotes_uses_only_the_page_of_the_quote_url():
    pages = {URL_A: "The tower was completed in 1889.", URL_B: PAGE}
    quotes = [
        quote("The tower was completed in 1889.", URL_A),
        quote("The tower was completed in 1889.", URL_B),  # true text, wrong page
        quote("610 000 malaria deaths", "https://example.com/unread", "contradicts"),
    ]
    checked = check_quotes(quotes, pages)
    assert [item.found_on_page for item in checked] == [True, False, False]


def test_check_quotes_keeps_every_quote_and_its_original_text():
    text = "“The tower was completed in 1889[1].”"
    quotes = [quote(text, URL_A), quote("An invented sentence here.", URL_A, "contradicts")]
    checked = check_quotes(quotes, {URL_A: "The tower was completed in 1889."})
    assert [(item.text, item.url, item.stance) for item in checked] == [
        (text, URL_A, "supports"),
        ("An invented sentence here.", URL_A, "contradicts"),
    ]
    assert [item.found_on_page for item in checked] == [True, False]


def test_check_quotes_with_no_quotes():
    assert check_quotes([], {URL_A: PAGE}) == []
