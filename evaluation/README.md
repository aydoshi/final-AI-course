# Evaluation files

The test set and its rules are described only in `LABELING.md`.

## Development claims

`dev_claims.csv` holds the 10 development claims (R3). Only these claims are used to improve the agent. They were drafted by the coding agent with web search and checked by us.

The file is UTF-8 CSV, comma-separated, with this header:

```text
id,claim,label,recent,event_date,source_url,note
```

| Column | Rule |
|---|---|
| `id` | `dev-01` to `dev-10` |
| `claim` | The claim in English, exactly as the agent receives it |
| `label` | `TRUE`, `FALSE` or `NOT ENOUGH DATA` |
| `recent` | `yes` if the fact is from 2026, otherwise `no`. This is not the `fresh` column of the test set |
| `event_date` | `YYYY-MM-DD`, or `YYYY` when no exact day exists |
| `source_url` | One page where a person can check the label |
| `note` | Why the label is right, one short sentence |

A field that contains a comma is wrapped in double quotes.
