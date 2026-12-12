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

Start the Streamlit page. It opens in your browser:

```powershell
streamlit run app.py
```

Run the tests. The tests use fakes for Gemini, Tavily and web pages, so they need no network and no keys:

```powershell
python -m pytest
```

Results of earlier checks are saved in the `.cache` folder (ignored by git). Delete the folder to clear the cache.

## 5. Evaluation

The evaluation measures how often a system gives the right verdict on claims that have labels. The code is in `evaluation/`.

### Claim sets

- **Development set** (`evaluation/dev_claims.csv`): 10 claims. We use only these claims to improve the agent and its prompt.
- **Test set** (`evaluation/claims_test.csv`): claims used only for the final measurement. Both team members label every test claim independently, without seeing each other's labels (`evaluation/labels_eldos.csv`, `evaluation/labels_aidos.csv`). The rules are in `evaluation/LABELING.md`. We do not use the test set to tune the agent. After the freeze (task V8) we do not change the agent code, prompt, limits or test set.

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

### Results

*Filled after the final run (V10).*

## 6. Limitations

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
