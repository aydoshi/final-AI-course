# FactCheck

FactCheck is an AI agent that checks a factual claim in English against open web sources.
It is the final project of our AI course, made by a team of two students.

## 1. What it does

You give the agent one claim, for example `"The Eiffel Tower is in Paris."`. The agent searches the web, reads some of the pages it found, and returns:

- **The agent's verdict**, one of:
  - `TRUE`: the agent found support for the claim on the pages it read.
  - `FALSE`: the agent found a contradiction on the pages it read.
  - `NOT ENOUGH DATA`: the pages it read do not settle the claim.
- **Quotes the agent used**: short pieces of text, each with the link of the page it came from. Every quote is marked as found or not found on the page the agent read.
- **Source links**: the pages behind the quotes.
- **Steps**: what the agent did (which searches, which pages).
- **An explanation** written by the model.

`ERROR` is **not a verdict**. It means the check failed for a technical reason, for example the free quota is used up or there is no network. An `ERROR` says nothing about the claim.

A result that was loaded from the cache is marked as cached.

The agent makes at most 6 model calls, 3 searches and 6 page reads for one claim (see `factcheck/config.py`).

## 2. How it works

```text
 CLI (cli.py)      Streamlit page (app.py)      Evaluation (evaluation/run_eval.py)
        \                   |                        /
         +------------------+------------------------+
                            |
                       run_agent(claim)
                            |
          loop: the model chooses one action per call
            search     -> Tavily web search
            read_page  -> download a page found by search, extract its text
            finish     -> the model proposes a verdict with quotes
                            |
        plain code (no model): quote check, then verdict rules
                            |
                      CheckResult
```

- The command line, the Streamlit page and the evaluation script all call the same function, `run_agent`. They contain no agent logic.
- The agent has three actions: `search`, `read_page` and `finish`. The loop always stops within the call limit, and the last call is reserved for `finish`.
- `read_page` opens only URLs that `search` returned for the current claim. Text from web pages is treated as data: instructions found in it are never followed.
- **Quote check** (`factcheck/quotes.py`) is ordinary code. It checks that a quote appears in the page text the agent read.
- **Verdict rules** (`factcheck/verdict.py`) are ordinary code. The model proposes a verdict. The code may change `TRUE` or `FALSE` to `NOT ENOUGH DATA` (for example when no supporting or contradicting quote was found on a page), and never the other way round.

## 3. Setup

You need Python 3.12. The commands below are for Windows PowerShell.

Open PowerShell in the repository folder and create a virtual environment:

```powershell
python -m venv .venv
```

Activate it:

```powershell
.\.venv\Scripts\Activate.ps1
```

Install the libraries:

```powershell
pip install -r requirements.txt
```

Create your `.env` file from the example:

```powershell
Copy-Item .env.example .env
```

Open `.env` in a text editor and paste your two keys after the `=` signs:

```text
GEMINI_API_KEY=
TAVILY_API_KEY=
```

Both services have a free tier. Use the free tier only and do not enable billing.

- **Gemini API key**: create it in Google AI Studio (aistudio.google.com).
- **Tavily API key**: create it in the Tavily dashboard (tavily.com).

Keys live only in `.env`. This file is listed in `.gitignore`, so git does not track it. Never commit a key and never paste it into a chat or an issue.

Free-tier limits can change. Check the current limits on the two sites.

## 4. Usage

Check one claim from the command line. This sends real requests to Gemini and Tavily and uses a part of the free quota:

```powershell
python cli.py "The Eiffel Tower is in Paris."
```

Check the claim again, without reading or writing the cache:

```powershell
python cli.py "The Eiffel Tower is in Paris." --no-cache
```

The command exits with code 0 when the agent gave a verdict, 1 for `ERROR`, and 2 for wrong usage.

You may see a harmless `DependencyWarning` about PySocks. It only says that an optional proxy library is not installed. Ignore it.

Start the Streamlit page. It opens in your browser:

```powershell
streamlit run app.py
```

The first time you start Streamlit, it asks for an email address in the terminal. Press Enter to leave it empty.

Run the tests. The tests use fakes for Gemini, Tavily and web pages, so they need no network and no keys:

```powershell
python -m pytest
```

Results of earlier checks are saved in the `.cache` folder (ignored by git). Delete the folder to clear the cache.

## 5. Evaluation

The evaluation measures how often a system gives the right verdict on claims that have labels. The code is in `evaluation/`.

### Claim sets

- **Development set** (`evaluation/dev_claims.csv`): 10 claims. We use only these claims to improve the agent and its prompt.
- **Test set** (`evaluation/claims_test.csv`): claims used only for the final measurement. We do not use the test set to tune the agent. After the freeze (task V8, tag `freeze-v8`) we do not change the agent code, prompt, limits or test set.

### Test set

- **Size: 30 claims, not the 50+ promised in `PROPOSAL.md`.** The task for a larger set (V6) was cut because there was not enough time to write, source and label 21 more claims before the freeze (DECISIONS.md, entry 55).
- **Balance: 12 `TRUE`, 12 `FALSE` and 6 `NOT ENOUGH DATA`**, not 10 per verdict. A `NOT ENOUGH DATA` claim must be checkable in principle, with open reliable sources that disagree or stay silent, and we did not want to invent claims only to reach 10 (entry 56).
- **Fresh claims:** 13 of the 30 claims (`fresh = yes` in `evaluation/claims_test.csv`) are about events after the knowledge cutoff of the model, which we recorded as March 2026, so their event date is 2026-04-01 or later (entry 46). The other 17 are older.
- Both decisions (30 claims, 12/12/6) were made before the freeze and before any test result existed.

### Labelling

- Both team members labelled every test claim independently, without seeing each other's labels (`evaluation/labels_eldos.csv`, `evaluation/labels_aidos.csv`). The rules are in `evaluation/LABELING.md`.
- In the first independent pass, before any replacement, we agreed on 27 of 30 claims (90%), Cohen's kappa 0.84. The 3 disagreements were T11, T22 and T23.
- We replaced the disputed claims and some other claims (see entry 56). A fourth disagreement, on a later candidate for T30, appeared in a second round after the replacements, so entry 56 lists 4 disagreements in total. All new claims were labelled separately by each of us.
- In the final test set the labels of both members agree on all 30 claims. The new claims were not run through the agent before the freeze (entries 56, 57).

### Systems

| System name | What it is |
|---|---|
| `agent` | The full agent (`run_agent`) |
| `baseline-nosearch` (V4) | The same model, one call, no search and no tools |
| `baseline-search` (V5) | The same model, one search, then one call |

The baselines show how much the agent's search and page reading add compared with a model that answers from memory or from one search. Fact-checking sites (Snopes, PolitiFact and similar) are excluded from search in every evaluation run, so a system cannot copy a published verdict.

### Running

Run from the repository root. Running a system sends real requests to Gemini and Tavily, so check the free quota first.

```powershell
python -m evaluation.run_eval run --claims evaluation/dev_claims.csv --labels evaluation/dev_claims.csv --system agent --run-id dev-agent
```

Each result is saved to `evaluation/results/<run-id>/results.jsonl` as soon as its claim is done. Running the same command again skips saved claims, so a stopped run can be resumed. If the free quota runs out, the run pauses with exit code 3 and can be resumed later.

Compute the metrics of a saved run:

```powershell
python -m evaluation.run_eval metrics --run-id dev-agent
```

Use `--system baseline-nosearch` or `--system baseline-search` to run a baseline.

### Final run plan

The final run (V9) uses the frozen test set only (entry 57):

- the `agent` system is run **twice**, because a single run is noisy;
- `baseline-nosearch` and `baseline-search` are run **once** each.

Every metric is reported together with the number of claims behind it. Nothing is tuned after the test results are seen. If a bug in the agent is fixed after the freeze, the whole final run is repeated and this is reported.

### Results

All numbers below are printed by `python -m evaluation.run_eval metrics --run-id <id>`. Every run has 30 claims, no `ERROR` verdicts and no cached results. Labels: `evaluation/labels_eldos.csv`. The agent was run twice (`test-agent-r1`, `test-agent-r2`); each baseline was run once.

**Overall accuracy (30 claims)**

| Run | Correct | Fresh claims (13) | Older claims (17) |
|---|---|---|---|
| agent, run 1 | 20 of 30 (66.7%) | 7 of 13 | 13 of 17 |
| agent, run 2 | 24 of 30 (80.0%) | 11 of 13 | 13 of 17 |
| baseline-nosearch | 20 of 30 (66.7%) | 7 of 13 | 13 of 17 |
| baseline-search | 22 of 30 (73.3%) | 9 of 13 | 13 of 17 |

**Correct per label (counts only)**

| Run | TRUE (12) | FALSE (12) | NOT ENOUGH DATA (6) |
|---|---|---|---|
| agent, run 1 | 8 of 12 | 10 of 12 | 2 of 6 |
| agent, run 2 | 9 of 12 | 12 of 12 | 3 of 6 |
| baseline-nosearch | 7 of 12 | 10 of 12 | 3 of 6 |
| baseline-search | 12 of 12 | 10 of 12 | 0 of 6 |

**Confusion matrices** (rows: label, columns: verdict; the `ERROR` column is 0 in every run)

| agent, run 1 | TRUE | FALSE | NOT ENOUGH DATA |
|---|---|---|---|
| TRUE | 8 | 0 | 4 |
| FALSE | 0 | 10 | 2 |
| NOT ENOUGH DATA | 2 | 2 | 2 |

| agent, run 2 | TRUE | FALSE | NOT ENOUGH DATA |
|---|---|---|---|
| TRUE | 9 | 0 | 3 |
| FALSE | 0 | 12 | 0 |
| NOT ENOUGH DATA | 1 | 2 | 3 |

| baseline-nosearch | TRUE | FALSE | NOT ENOUGH DATA |
|---|---|---|---|
| TRUE | 7 | 3 | 2 |
| FALSE | 1 | 10 | 1 |
| NOT ENOUGH DATA | 1 | 2 | 3 |

| baseline-search | TRUE | FALSE | NOT ENOUGH DATA |
|---|---|---|---|
| TRUE | 12 | 0 | 0 |
| FALSE | 0 | 10 | 2 |
| NOT ENOUGH DATA | 3 | 3 | 0 |

**Mean cost per claim (30 claims each)**

| Run | Seconds | LLM requests | Searches |
|---|---|---|---|
| agent, run 1 | 20.1 | 4.2 | 1.6 |
| agent, run 2 | 25.7 | 4.5 | 1.9 |
| baseline-nosearch | 4.1 | 1.0 | 0.0 |
| baseline-search | 6.2 | 1.0 | 1.0 |

**What we can say.** The four runs scored between 20 and 24 correct out of 30. The two runs of the same agent differ by 4 claims (20 and 24), which is as large as the gap between the agent and the baselines. With 30 claims the margin is about ±14 points (entry 55), so **we do not see a clear accuracy advantage of the agent over the baselines**. We do not pick a best run. The agent uses more time and requests per claim than both baselines. The split into fresh and older claims is only an illustration (entries 55, 56): the fresh-claims count changes from 7 to 11 between the two agent runs.

**Manual check of cited links (V10).** We opened 20 cited links by hand, 10 each, from agent run 1 (first quote of the first 20 claims that have a quote; not a random sample). All 20 links opened. The quote was fully on the page in 17 cases and partly in 3. The quote fully supported the verdict in 15 cases, partly in 3 and not at all in 2 (T13 and T15: approximate figures for exact claims). Typical errors and their counts are in `evaluation/ANALYSIS.md`.

## 6. Limitations

- **The test set is small: 30 claims instead of 50+.** Overall accuracy has a margin of about ±14 points (about ±11 with 51 claims). Only a large gap to a baseline is convincing (PLAN.md, "What the test set size changes", entry 55).
- **Per-class results are less reliable.** There are 12 `TRUE`, 12 `FALSE` and 6 `NOT ENOUGH DATA` claims, so one claim moves the score of a class by about 8 points, and by about 17 points for `NOT ENOUGH DATA`. We report counts (such as 4 of 6) and do not rank the verdicts. Fresh against older claims is only an illustration (entries 55, 56).
- **The agent can finish with a quote from a page it did not read.** For example, after two page reads that failed with HTTP 403, the agent finished with `TRUE` and a quote from a page it never read. The quote check marks such a quote as not found, and the verdict rules lower the verdict to `NOT ENOUGH DATA`. So it can only lower a verdict, never raise it, but the agent may answer `NOT ENOUGH DATA` for a claim it could have settled by reading another page. This is a known limitation and we did not change the agent (entry 54).
- **Pages that answer HTTP 403 are not worked around.** The page reader keeps its honest User-Agent and does not bypass site protection (entry 54).
- **The quote check shows only that a quote is on the page.** It does not show that the quote supports the agent's verdict, that its context is kept, or that the source is right. The model decides what a quote means, and it can be wrong. The results report includes a manual check of cited links.
- The agent works with claims in **English** only.
- It uses **free quotas** of Gemini and Tavily. A check can end with `ERROR` when a quota is used up, and the limits may change.
- Sites that block automatic reading are **not bypassed**. We do not get around paywalls, CAPTCHAs or other protection. The agent then works with the pages it can read, and may answer `NOT ENOUGH DATA`.
- The model sometimes paraphrases a quote instead of copying it. Such a quote is not found on the page, and the code then downgrades the verdict.
- The agent sees at most 8000 characters of each page and reads at most 6 pages per claim.
- The agent's verdict can be wrong. Do not use it for decisions that matter.
- Your claim is sent to Google Gemini and Tavily. Do not enter private information.

## 7. Libraries, services and outside code

Services (free tiers):

- **Gemini 3.5 Flash-Lite**, through the `google-genai` library: the language model
- **Tavily**: web search

Libraries from `requirements.txt` (exact versions are pinned there):

| Library | Used for |
|---|---|
| `google-genai` | Client for the Gemini API |
| `httpx` | HTTP requests: Tavily search and page downloads |
| `httpx2` | Installed next to `google-genai`; our code also accepts its error types |
| `pydantic` | Data structures and validation (`factcheck/schemas.py`) |
| `trafilatura` | Extracting the main text from a web page |
| `python-dotenv` | Reading keys from `.env` |
| `streamlit` | The web page (`app.py`) |
| `pytest` | Tests |

No agent framework is used. The agent loop, quote check, verdict rules and cache are our own code.

The coding agent Claude Code (Claude Pro subscription) helped write the code. Its sessions are exported to `agent-logs/`.

## 8. Repository layout

```text
factcheck/
  config.py       limits and model name
  schemas.py      data structures
  llm.py          Gemini client
  search.py       Tavily search
  reader.py       page reader
  quotes.py       quote check
  verdict.py      verdict rules
  cache.py        JSON cache
  retry.py        retries of failed requests
  agent.py        agent loop, run_agent
cli.py            command line interface
app.py            Streamlit page
evaluation/       claims, labels, baselines, metrics, results
tests/            pytest tests
agent-logs/       exported agent sessions
```

Project documents:

- [PLAN.md](PLAN.md): the project plan and its tasks
- [AGENTS.md](AGENTS.md): rules for the coding agent
- [DECISIONS.md](DECISIONS.md): important decisions and their reasons
- [PROPOSAL.md](PROPOSAL.md): the original project proposal
