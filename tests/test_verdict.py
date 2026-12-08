import itertools

import pytest

from factcheck.schemas import Quote
from factcheck.verdict import apply_verdict_rules

URL = "https://example.com/page"


def quote(stance: str, found: bool, text: str = "A quote from the page.") -> Quote:
    return Quote(text=text, url=URL, stance=stance, found_on_page=found)


# Every proposed verdict with one quote of every stance, found or not.
EXPECTED = {
    ("TRUE", "supports", True): "TRUE",
    ("TRUE", "supports", False): "NOT ENOUGH DATA",
    ("TRUE", "contradicts", True): "NOT ENOUGH DATA",
    ("TRUE", "contradicts", False): "NOT ENOUGH DATA",
    ("FALSE", "supports", True): "NOT ENOUGH DATA",
    ("FALSE", "supports", False): "NOT ENOUGH DATA",
    ("FALSE", "contradicts", True): "FALSE",
    ("FALSE", "contradicts", False): "NOT ENOUGH DATA",
    ("NOT ENOUGH DATA", "supports", True): "NOT ENOUGH DATA",
    ("NOT ENOUGH DATA", "supports", False): "NOT ENOUGH DATA",
    ("NOT ENOUGH DATA", "contradicts", True): "NOT ENOUGH DATA",
    ("NOT ENOUGH DATA", "contradicts", False): "NOT ENOUGH DATA",
}


def test_table_covers_every_combination():
    combinations = itertools.product(
        ["TRUE", "FALSE", "NOT ENOUGH DATA"], ["supports", "contradicts"], [True, False]
    )
    assert set(combinations) == set(EXPECTED)


@pytest.mark.parametrize(("proposed", "stance", "found"), list(EXPECTED))
def test_one_quote(proposed, stance, found):
    assert apply_verdict_rules(proposed, [quote(stance, found)]) == EXPECTED[(proposed, stance, found)]


@pytest.mark.parametrize(
    ("proposed", "expected"),
    [("TRUE", "NOT ENOUGH DATA"), ("FALSE", "NOT ENOUGH DATA"), ("NOT ENOUGH DATA", "NOT ENOUGH DATA")],
)
def test_no_quotes(proposed, expected):
    assert apply_verdict_rules(proposed, []) == expected


def test_true_is_kept_when_only_one_of_several_quotes_counts():
    quotes = [
        quote("supports", False),  # invented
        quote("contradicts", True),  # found, wrong stance
        quote("supports", True),  # the one that counts
        quote("contradicts", False),
    ]
    assert apply_verdict_rules("TRUE", quotes) == "TRUE"


def test_false_is_kept_when_only_one_of_several_quotes_counts():
    quotes = [quote("supports", True), quote("contradicts", False), quote("contradicts", True)]
    assert apply_verdict_rules("FALSE", quotes) == "FALSE"


def test_several_quotes_where_none_counts():
    quotes = [quote("supports", False), quote("contradicts", True), quote("supports", False)]
    assert apply_verdict_rules("TRUE", quotes) == "NOT ENOUGH DATA"
    quotes = [quote("contradicts", False), quote("supports", True)]
    assert apply_verdict_rules("FALSE", quotes) == "NOT ENOUGH DATA"


def test_found_quotes_of_both_stances_keep_true_and_false():
    # The rules only ask for one found quote of the needed stance (PLAN.md, section 2).
    quotes = [quote("supports", True), quote("contradicts", True)]
    assert apply_verdict_rules("TRUE", quotes) == "TRUE"
    assert apply_verdict_rules("FALSE", quotes) == "FALSE"


def test_quotes_are_not_changed():
    quotes = [quote("supports", False), quote("contradicts", True)]
    before = [item.model_copy() for item in quotes]
    apply_verdict_rules("TRUE", quotes)
    assert quotes == before
