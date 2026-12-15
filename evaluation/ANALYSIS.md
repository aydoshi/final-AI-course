# V10 error analysis

This report uses only the files in `evaluation/results/` from the final run (V9) and the manual link check (V10). Labels come from `evaluation/labels_eldos.csv`, as recorded in each run's `run.json`.

Short names for source files used below:

| Name | File |
|---|---|
| `r1` | `evaluation/results/test-agent-r1/` |
| `r2` | `evaluation/results/test-agent-r2/` |
| `nosearch` | `evaluation/results/test-baseline-nosearch/` |
| `search` | `evaluation/results/test-baseline-search/` |
| `link_check.csv` | `evaluation/results/link_check.csv` |

Every run has 30 claims, one attempt per claim, no cached results and no `ERROR` verdicts (`results.jsonl` of each run).

## 1. Results of the four runs

Correct verdicts out of claims. Source: `metrics.json` of each run.

| Run | Overall | TRUE claims | FALSE claims | NOT ENOUGH DATA claims |
|---|---|---|---|---|
| Agent, run 1 (`r1`) | 20 / 30 | 8 / 12 | 10 / 12 | 2 / 6 |
| Agent, run 2 (`r2`) | 24 / 30 | 9 / 12 | 12 / 12 | 3 / 6 |
| Baseline without search (`nosearch`) | 20 / 30 | 7 / 12 | 10 / 12 | 3 / 6 |
| Baseline with one search (`search`) | 22 / 30 | 12 / 12 | 10 / 12 | 0 / 6 |

Fresh and older claims (correct / claims, `fresh` and `older` in `metrics.json`; same numbers as in the README): `r1` 7 / 13 and 13 / 17, `r2` 11 / 13 and 13 / 17, `nosearch` 7 / 13 and 13 / 17, `search` 9 / 13 and 13 / 17. All four runs score the same on older claims; the differences are on fresh claims.

Mean cost per claim over 30 claims. Source: `cost.mean` in `metrics.json` of each run.

| Run | Seconds | LLM requests | Input tokens | Output tokens | Searches |
|---|---|---|---|---|---|
| `r1` | 20.1 | 4.2 | 14,449.1 | 280.8 | 1.6 |
| `r2` | 25.7 | 4.5 | 17,349.3 | 308.1 | 1.9 |
| `nosearch` | 4.1 | 1.0 | 189.4 | 85.6 | 0.0 |
| `search` | 6.2 | 1.0 | 1,871.7 | 68.2 | 1.0 |

## 2. Manual link check

Source: `link_check.csv`. 20 links were checked by hand, 10 by each team member.

| Question | yes | partly | no |
|---|---|---|---|
| `link_opens`: the link opens | 20 | 0 | 0 |
| `quote_on_page`: the quote is on the page | 17 | 3 | 0 |
| `quote_supports`: the quote supports the agent's verdict | 15 | 3 | 2 |

The three `partly` rows for `quote_on_page` are T01 (photo caption not visible), T02 (motivation worded differently on the page) and T20 (a word differs). The two `no` rows for `quote_supports` are T13 and T15 (section 3d).

Limits of this sample:

- It covers only agent run 1 (`r1`). The verdicts, URLs and quotes in `link_check.csv` match `r1/results.jsonl`.
- It covers the first 20 claims of `r1` that have a quote: T01–T21 without T09. T09 has no quote in `r1/results.jsonl`.
- It checks one quote per claim, the first one. 6 of these 20 claims (T05, T10, T13, T15, T16, T20) have a second quote in `r1/results.jsonl`, which was not checked.
- It is not a random sample, and 20 links are too few for a precise rate.

The quote check in code shows only that a quote appears on the page the agent read. This manual check is the only measure of whether a quote supports the verdict: 15 of 20 links fully did (`link_check.csv`).

## 3. Typical errors

Appendix A lists every claim where at least one of `r1`, `r2` and `search` disagrees with the label.

### a) Quote taken from a search snippet while the page was not read

In these cases the model cited a URL whose page the agent never read successfully. The quote matches the search snippet for that URL in `cache/searches/` (compared with `normalize()` from `factcheck/quotes.py`). Because no page text was stored for that URL, the quote got `found_on_page: false` and the code downgraded the proposed verdict to NOT ENOUGH DATA. Source: `quotes`, `details.proposed_verdict` and `details.steps` in `results.jsonl`, and `cache/searches/` of each run.

| Run | Claim | Label | Proposed → final | What happened to the cited page |
|---|---|---|---|---|
| `r1` | T01 | TRUE | TRUE → NOT ENOUGH DATA | never opened |
| `r1` | T17 | TRUE | TRUE → NOT ENOUGH DATA | never opened |
| `r1` | T25 | FALSE | FALSE → NOT ENOUGH DATA | never opened |
| `r2` | T14 | TRUE | TRUE → NOT ENOUGH DATA | page too large (over 2,000,000 bytes) |
| `r2` | T16 | TRUE | TRUE → NOT ENOUGH DATA | timeout after 15 seconds |
| `r2` | T17 | TRUE | TRUE → NOT ENOUGH DATA | blocked, HTTP 403 |

This caused 3 of the 10 wrong answers in `r1` and 3 of the 6 wrong answers in `r2` (`results.jsonl`, `metrics.json`).

T17 in detail (`details.steps` in `r1` and `r2`):

- `r1`: the agent tried two nba.com pages (both HTTP 403) and the Wikipedia page (over 2,000,000 bytes, not read). It then cited an ESPN page it never opened.
- `r2`: the agent tried the cited nba.com page (HTTP 403), an olympics.com page (timeout) and a wizardofodds.com page (SSL network error). It then cited the nba.com page it could not read.

In the manual check the ESPN link from `r1` opens and the quote is on the page (`link_check.csv`, T17). So the problem was access to the page, not an invented quote.

**Second subtype: the page was read, but the quote wording differs slightly.** The agent read the page and the quote is a close paraphrase of the page text, so the exact-match check gave `found_on_page: false` and the code downgraded the proposed verdict to NOT ENOUGH DATA. Source: `quotes`, `details.proposed_verdict` in `results.jsonl`.

| Run | Claim | Label | Proposed → final | Effect |
|---|---|---|---|---|
| `r1` | T02 | TRUE | TRUE → NOT ENOUGH DATA | correct TRUE turned into a wrong answer |
| `r1` | T20 | TRUE | TRUE → NOT ENOUGH DATA | correct TRUE turned into a wrong answer |
| `r1` | T23 | NOT ENOUGH DATA | TRUE → NOT ENOUGH DATA | final answer matches the label |
| `r2` | T23 | NOT ENOUGH DATA | TRUE → NOT ENOUGH DATA | final answer matches the label |

T20 in detail: the `r1` quotes are "Release 2026-11-09" and "Released 2026-11-09". By hand the quote is `partly` on the page and `partly` supports the verdict, because a word differs and the model is not named in the quote (`link_check.csv`). Both quotes got `found_on_page: false` and the verdict became NOT ENOUGH DATA (`r1/results.jsonl`). In `r2` the quote names the model and the date, was found on the page, and the verdict was TRUE (`r2/results.jsonl`).

In T23 the downgrade happened to match the label, so it did no harm there. In T02 and T20 it cost 2 of the 10 wrong answers in `r1`.

One more `found_on_page: false` case does not fit either subtype: in T30 (`r1`) the page was never opened and the quote is not in the stored snippet (`results.jsonl`, `cache/searches/`).

### b) Verdict instability between agent runs

The same frozen agent gave a different verdict in run 1 and run 2 on 11 of 30 claims: T01, T02, T09, T14, T15, T16, T20, T25, T27, T29, T30 (`r1/results.jsonl`, `r2/results.jsonl`). Overall accuracy moved from 20/30 to 24/30 (`metrics.json`). This gap is as large as the gap between the agent and the baselines in section 1.

### c) Confident TRUE or FALSE on NOT ENOUGH DATA claims

6 test claims are labelled NOT ENOUGH DATA: T13, T15, T23, T27, T29, T30 (`labels_eldos.csv`). Number of them answered TRUE or FALSE (`confusion` in `metrics.json`, ids from `results.jsonl`):

| Run | TRUE or FALSE on these 6 claims | Claims |
|---|---|---|
| `r1` | 4 (2 TRUE, 2 FALSE) | T13 F, T15 F, T27 T, T29 T |
| `r2` | 3 (1 TRUE, 2 FALSE) | T13 F, T27 F, T30 T |
| `nosearch` | 3 (1 TRUE, 2 FALSE) | T13 F, T15 F, T30 T |
| `search` | 6 (3 TRUE, 3 FALSE) | all six |

T13 was answered FALSE by all four runs.

### d) A quote that is real but weaker than the claim

The quote is on the page, but it does not cover everything the claim states. This can happen even when the verdict is right (T16), so a weak quote is not always a wrong answer. Source: `link_check.csv` (run 1, first quote) and `quotes` in `results.jsonl`.

- **T13** ("Exactly 18,000 soldiers were killed at the Battle of Waterloo", label NOT ENOUGH DATA). `r1` answered FALSE. Its first quote is on the page, but by hand it does not support the verdict: it "covers only French losses and all figures are approximate" (`link_check.csv`). `r2` also answered FALSE with a quote of approximate totals ("Total: 24,000 …") that was found on the page (`r2/results.jsonl`).
- **T15** ("Exactly 50,000,000 people … died during the 1918 influenza pandemic", label NOT ENOUGH DATA). `r1` answered FALSE with a quote that gives a range of 17 to 100 million; by hand it does not support the verdict (`link_check.csv`). In `r2` the model also proposed FALSE, but its only quote had the stance `supports`, and the final verdict became NOT ENOUGH DATA (`r2/results.jsonl`).
- **T16** ("Alexander Zverev won the 2026 US Open men's singles final on September 13, 2026", label TRUE). The `r1` verdict TRUE is correct; only the first quote is weaker than the claim. The first quote in `r1` names the winner and the final but not the date: `quote_supports` is `partly`, "date not in quote" (`link_check.csv`). `r1` also has a second quote from the same page, "| Date | September 13, 2026 |", found on the page, and the verdict was TRUE (`r1/results.jsonl`). The link check did not look at that second quote.
- **T20** is also a weak quote (a word differs, the model is not named), but there it caused a wrong answer, so it is explained in section 3a.

## 4. Limitations

- **30 claims.** Every number above rests on 30 claims (`metrics.json`). One claim moves overall accuracy by about 3 points.
- **Per-label numbers are unreliable.** There are 12 TRUE, 12 FALSE and 6 NOT ENOUGH DATA claims (`metrics.json`). One claim moves a per-label score by 8 to 17 points. We report counts and do not rank the labels.
- **The agent is not clearly better than one search.** The agent scored 20 and 24 out of 30, the one-search baseline 22 and the no-search baseline 20 (`metrics.json`). The two agent runs differ by more than the agent differs from the baselines (section 3b). The agent costs about 4 to 5 LLM requests per claim against 1 for the baselines (`metrics.json`).
- **The quote check is narrow.** It shows only that a quote appears on the page the agent read. Whether the quote supports the verdict was checked by hand for 20 links from run 1 only (section 2).
- **No tuning after the freeze.** This analysis was written after the freeze (V8). Nothing in it was used to change the agent code, prompt, limits or test set.

## Appendix A. Claims where at least one system disagrees with the label

Label from `labels_eldos.csv`, verdicts from `results.jsonl` of each run. "Quote not found" means at least one quote in that run has `found_on_page: false`.

| id | label | agent_r1 | agent_r2 | baseline_search | r1 quote not found | r2 quote not found |
|---|---|---|---|---|---|---|
| T01 | TRUE | NOT ENOUGH DATA | TRUE | TRUE | yes | no |
| T02 | TRUE | NOT ENOUGH DATA | TRUE | TRUE | yes | no |
| T09 | FALSE | NOT ENOUGH DATA | FALSE | NOT ENOUGH DATA | no | no |
| T13 | NOT ENOUGH DATA | FALSE | FALSE | FALSE | no | no |
| T14 | TRUE | TRUE | NOT ENOUGH DATA | TRUE | no | yes |
| T15 | NOT ENOUGH DATA | FALSE | NOT ENOUGH DATA | FALSE | no | no |
| T16 | TRUE | TRUE | NOT ENOUGH DATA | TRUE | no | yes |
| T17 | TRUE | NOT ENOUGH DATA | NOT ENOUGH DATA | TRUE | yes | yes |
| T20 | TRUE | NOT ENOUGH DATA | TRUE | TRUE | yes | no |
| T22 | FALSE | FALSE | FALSE | NOT ENOUGH DATA | no | no |
| T23 | NOT ENOUGH DATA | NOT ENOUGH DATA | NOT ENOUGH DATA | TRUE | yes | yes |
| T25 | FALSE | NOT ENOUGH DATA | FALSE | FALSE | yes | no |
| T27 | NOT ENOUGH DATA | TRUE | FALSE | FALSE | no | no |
| T29 | NOT ENOUGH DATA | TRUE | NOT ENOUGH DATA | TRUE | no | no |
| T30 | NOT ENOUGH DATA | NOT ENOUGH DATA | TRUE | TRUE | yes | no |
