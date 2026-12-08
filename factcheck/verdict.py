"""Verdict rules (PLAN.md, section 2): code may downgrade a verdict, never upgrade it.

A quote that was found on the page shows only that the text is there; the
stance comes from the LLM and can be wrong.
"""

from typing import Literal

from factcheck.schemas import Quote

ProposedVerdict = Literal["TRUE", "FALSE", "NOT ENOUGH DATA"]

# The stance a found quote needs for the verdict to stay.
NEEDED_STANCE = {"TRUE": "supports", "FALSE": "contradicts"}


def apply_verdict_rules(proposed: ProposedVerdict, quotes: list[Quote]) -> ProposedVerdict:
    """The final verdict for a verdict the model proposed. ERROR never comes here.

    TRUE needs a found "supports" quote and FALSE a found "contradicts" quote;
    otherwise they become NOT ENOUGH DATA. NOT ENOUGH DATA always stays.
    """
    if proposed == "NOT ENOUGH DATA":
        return proposed
    needed = NEEDED_STANCE[proposed]
    if any(quote.found_on_page and quote.stance == needed for quote in quotes):
        return proposed
    return "NOT ENOUGH DATA"
