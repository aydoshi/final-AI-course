# Labelling rules

These rules apply to the test set (PLAN.md, V1 and V2).
Only the two team members write and label test claims. The coding agent does not.

## Files

| File | Content | Who edits it |
|---|---|---|
| `claims_test.csv` | The claims, with no labels | Both members |
| `labels_eldos.csv` | Eldos's labels | Eldos only |
| `labels_aidos.csv` | Aidos's labels | Aidos only |

The shared claims file has no label column, so writing a claim does not show
anyone a label.

## Labels

- **TRUE**: at least one open, reliable source clearly confirms the claim.
- **FALSE**: at least one open, reliable source clearly refutes the claim.
- **NOT ENOUGH DATA**: the claim can be checked in principle, but the open web
  has no clear answer, or reliable sources contradict each other.

Opinions, predictions and vague statements are left out of the set.
They are not labelled `NOT ENOUGH DATA`.

## Sources

- Reliable sources: official sites, Reuters, AP, BBC, and Wikipedia when the
  statement has a citation.
- The source must be open. Paywalled sources are not used.
- Fact-checking sites (Snopes, PolitiFact, FactCheck.org, Full Fact and
  similar) are not used as the reference source.
- In your labels file, `source_url` is the page that settles the claim, and
  `source_quote` is copied word for word from it. For `NOT ENOUGH DATA`, explain
  in `notes` what you searched and why it does not settle the claim.

## Writing a claim

- One claim states one fact.
- English only.
- Use concrete dates, numbers and names. Do not use words such as "recently",
  "many" or "about".

## Fresh events

A claim is fresh (`fresh = yes`) when its event happened after the knowledge
cutoff of the model the agent uses.

- Model: Gemini 3.5 Flash-Lite (DECISIONS.md, entries 28 and 30).
- Knowledge cutoff: **March 2026** (DECISIONS.md, entry 46).
- Rule: fresh = `event_date` after March 2026, that is 2026-04-01 or later.

`event_date` is the date of the event in the claim, as `YYYY-MM-DD`.

## Independent labelling (V2)

- Each member labels every claim in `claims_test.csv` in their own labels file.
- Each member fills only their own file and does not open the other's file
  until both are done.
- When both are done, we compare the files together. Disagreements are resolved
  together in V2: the claim is replaced, and V2 records how many claims there
  were and which ones.

## Target

30 claims: 10 `TRUE`, 10 `FALSE`, 10 `NOT ENOUGH DATA`. At least 10 are fresh.

## File format

All files are UTF-8 CSV with commas.

`claims_test.csv`:

```text
id,claim,fresh,event_date,added_by,notes
```

- `id`: `T` and two digits, such as `T01`; unique
- `fresh`: `yes` or `no`
- `event_date`: `YYYY-MM-DD`

`labels_eldos.csv` and `labels_aidos.csv`:

```text
id,label,source_url,source_quote,notes
```

- `id`: an id from `claims_test.csv`; unique within the file
- `label`: `TRUE`, `FALSE` or `NOT ENOUGH DATA`

`tests/test_claims_format.py` checks these formats.
