# FactCheck: Development Plan

## 1. Goal

FactCheck is an AI agent that checks a factual claim in English against open web sources. It returns a verdict, word-for-word quotes, source links and a short explanation.

The project is complete when:

1. A user can check a claim from start to finish. The command line (CLI) is required. A simple Streamlit page is the planned interface, and it is the last thing we would cut.
2. Every `TRUE` or `FALSE` verdict has at least one quote that our code found on the source page.
3. The agent has been measured against a baseline on a labelled test set.
4. All course deliverables are ready and the release is tagged `v1.0`.

### Constraints

- **Time:** 4 to 6 working days of development, so the scope is fixed and the cut order is agreed in advance (section 7).
- **Budget:** one paid item only: the Claude Pro subscription, which includes Claude Code. No API billing in any account. Free quotas are assumptions until we check them in F3.
- **Understanding:** we can explain every line. No agent framework.

### Out of scope

Opinions and predictions, languages other than English, paywalled pages, user accounts, databases, multi-agent designs, source-reliability scoring and public deployment.

## 2. Technical design

```text
CLI -----------+
Streamlit UI --+--> run_agent(claim)
Evaluation ----+         |
                    Agent loop
                     |-- search(query)
                     |-- read_page(url)
                     `-- finish(verdict, quotes, explanation)
                         |
                    Quote check and verdict rules (plain code)
                         |
                    Result: verdict, quotes, links, steps
```

The CLI, UI and evaluation all call the same `run_agent` function, so we measure the same agent that we demonstrate.

| Part | Choice |
|---|---|
| Language | Python |
| LLM | Gemini 3.5 Flash-Lite, free tier (confirmed in F3 and F4, see DECISIONS.md entries 28 and 30) |
| Search | Tavily, free tier (confirmed in F3, see DECISIONS.md entry 28) |
| Page reading | `httpx` and `trafilatura` |
| Data validation | Pydantic |
| Web interface | Streamlit |
| Tests | pytest, with no network calls |
| Cache | JSON files |
| Coding agent | Claude Code on the Claude Pro subscription |
| Local config | python-dotenv, loads `.env` at startup (see DECISIONS.md, entry 29) |

### Verdict rules

| Outcome | Rule |
|---|---|
| `TRUE` | The agent concludes the claim is correct, and at least one supporting quote is verified |
| `FALSE` | The agent concludes the claim is wrong, and at least one contradicting quote is verified |
| `NOT ENOUGH DATA` | The search worked, but the evidence does not settle the claim or no quote could be verified |
| `ERROR` | A technical failure, such as no network, no quota or no valid answer from the model. This is not a verdict |

The LLM proposes a verdict. Code can downgrade `TRUE` or `FALSE` to `NOT ENOUGH DATA`, but never the reverse.

### Agent limits (starting values)

- 6 LLM calls per claim, the last one reserved for `finish`. Retries after a failed request do not count here, but they do use quota
- 3 searches per claim
- 6 page reads per claim; failed attempts count
- 8,000 characters per page
- 15 seconds per page request
- Only URLs returned by search can be opened

### Changes from the proposal

Each change is also recorded in `DECISIONS.md`.

| Proposal | Now | Reason |
|---|---|---|
| Full evaluation is a stretch goal | Evaluation is required | The course requires a measured AI feature |
| Claude API, $20–50 | Gemini free tier, no API billing | Budget |
| Quote extraction is a separate tool | Quotes are part of `finish`, then checked by code | Simpler, and catches invented quotes |
| One baseline | A second baseline is planned (P1) | Shows whether the agent loop helps beyond a single search |

## 3. Priorities and dependencies

| Priority | Meaning |
|---|---|
| **P0** | Required. Never cut |
| **P1** | Planned. Cut only in the order in section 7 |
| **P2** | Optional. Started only when no P0 or P1 task is waiting on us |

Size: **S** is up to 1 hour, **M** is 1 to 3 hours, **L** is 3 to 5 hours.

All P0 tasks together are about 26 to 64 hours, and the full plan is about 33 to 78 hours, including labelling and defense preparation. If work runs near the upper estimates, we start cutting early.

**A P0 task never depends on a P1 or P2 task.** Cutting an optional task therefore never blocks the release. Optional tasks that affect the evaluation must be finished or cut before the freeze (V8).

```mermaid
graph LR
    F[F. Foundation] --> A[A. Agent core]
    A --> E[E. Evidence]
    E --> R[R. Reliability]
    F --> V[V. Evaluation]
    R --> V
    R -.-> U[U. Web interface]
    V --> D[D. Release]
    U -.-> D
```

Dotted arrows are optional. Collecting claims (V1) can start right after F1. The web interface and the evaluation do not depend on each other.

## 4. Development stages

### Stage F. Foundation

- [x] **F1. Planning files** (P0, S; depends on: none)
  - Commit `PLAN.md` before any code
  - Write `AGENTS.md`: project rules, code style and limits for the coding agent
  - Start `DECISIONS.md` and `agent-logs/`
- [x] **F2. Repository setup** (P0, S; depends on: F1)
  - Create the folder structure and `requirements.txt`
  - Add `.gitignore` and `.env.example`; keep real keys only in `.env`
- [x] **F3. Service check** (P0, S; depends on: F2)
  - Create Gemini and Tavily keys without adding a card
  - Check every limit in the table below
  - Record the real values in `DECISIONS.md`
- [x] **F4. Model check** (P0, S; depends on: F3)
  - Try tool calling on 5 simple claims
  - Keep the model or choose a replacement

| Service | What to check | What we need | If it is not met |
|---|---|---|---|
| Gemini | The key works on our account without billing, and the model is on the free tier | Yes | Choose another free model |
| Gemini | Requests per day | 450 or more for a final run in one quota period | 210–449: split the run over two periods. Below 210: choose another model |
| Gemini | Requests per minute | 5 or more | Slow the run down, or reduce the test set |
| Gemini | Tokens per minute | 75,000 or more | Shorten the page text |
| Gemini | Tool calling, tested in F4 | Valid calls on 5 of 5 claims | Simplify the prompt, then choose another model |
| Gemini | When the quota resets, and whether it is shared by all keys in a project | Known | Plan the final run around it |
| Gemini | How free-tier data is used | Acceptable for public claims | Choose another provider |
| Tavily | Credits left and when they renew | 400 or more | Two searches per claim, or a second free search service |
| Tavily | Price of a basic search | 1 credit | Recalculate the budget |
| Tavily | Excluding domains works on the free plan | Yes | Filter the results in our code |
| Tavily | Behaviour at the limit | Requests stop, nothing is charged | Do not use it |
| Claude Code | Works on the Pro subscription, with no API key set in the environment | Yes | Log in again with the subscription, unset the API key |

The Gemini numbers come from the full final run: up to 408 requests (stage V) plus retries. The Tavily number is about 200 searches for the final run and 200 for development and the demo.

**Expected result:** a clean repository and services with known limits.

**Done when:**
- the commit with `PLAN.md` comes before the first code commit;
- `.env` is ignored by git;
- every row of the table has a real value or an agreed replacement;
- the chosen model returns valid tool calls on all 5 claims.

Stage A does not start until these are met.

### Stage A. Agent core

- [x] **A1. Data schemas** (P0, S; depends on: F4)
  - Define the claim, quote, step and result structures
- [x] **A2. LLM client** (P0, M; depends on: A1)
  - Send messages and tool definitions, return a parsed response
  - Count requests and tokens
- [x] **A3. Search tool** (P0, S; depends on: A1)
  - Return title, URL and snippet for each result
  - Support a list of excluded domains
- [x] **A4. Agent loop** (P0, L; depends on: A2, A3)
  - Write the system prompt
  - Run the chosen tool, return its output to the model, repeat until `finish`
  - Stop at the call limit
  - Record every step
- [x] **A5. CLI** (P0, S; depends on: A4)
  - Print the steps, verdict, quotes, links and explanation

**Expected result:** a claim typed in the terminal gives a provisional verdict with links. Quotes are added in stage E.

**Done when:**
- the agent chooses its own search queries;
- the loop always stops within the call limit;
- a test with a fake LLM confirms the limit.

### Stage E. Evidence and verification

- [x] **E1. Page reader** (P0, M; depends on: A1)
  - Download a page and extract the main text
  - Refuse URLs that did not come from search
  - Return a clear message for blocked, empty or non-HTML pages
- [x] **E2. Evidence in the agent** (P0, M; depends on: A4, E1)
  - Add `read_page` to the loop
  - Require each quote to carry its URL and say whether it supports or contradicts the claim
  - Tell the model to treat page text as data, never as instructions
- [x] **E3. Quote check** (P0, M; depends on: A1)
  - Normalise spaces, quotation marks and letter case
  - Accept a quote only if it appears in the page text the agent read
- [x] **E4. Verdict rules** (P0, S; depends on: A5, E2, E3)
  - Apply the rules from section 2

**Expected result:** every `TRUE` or `FALSE` verdict rests on quotes a user can find on the page.

**Done when:**
- tests show that a real quote passes and an invented one is rejected;
- a test shows that `TRUE` with no verified quote becomes `NOT ENOUGH DATA`;
- an unavailable page does not stop the agent.

### Stage R. Reliability

- [x] **R1. Error handling** (P0, M; depends on: E4)
  - Retry on rate limits and temporary failures, with a pause
  - Return `ERROR` with a readable reason
- [x] **R2. Cache** (P0, M; depends on: E4)
  - Save search results, pages and finished checks on disk
  - Mark cached results as cached
  - Ignore a finished check if the prompt, model or limits have changed
- [x] **R3. Development run** (P0, M; depends on: R1, R2)
  - Write 10 development claims, separate from the test set
  - Run them and fix crashes

**Expected result:** a stable agent that can be demonstrated and measured.

**Done when:**
- all 10 development claims finish without a crash;
- a new claim with no network gives `ERROR` and a clear message;
- a repeated claim uses no API quota.

### Stage U. Web interface

- [x] **U1. Streamlit page** (P1, M; depends on: R1, R2)
  - Claim input, verdict and short explanation
  - Supporting and contradicting quotes with links
- [x] **U2. Agent steps** (P1, S; depends on: U1)
  - List the searches and opened pages
- [x] **U3. Visual polish** (P2, S; depends on: U2)

The page only displays what `run_agent` returns. It contains no agent logic.

**Expected result:** a person who has never seen the project can check a claim.

**Done when** (if the stage is kept):
- a new claim can be checked entirely in the browser;
- errors appear as messages, not stack traces;
- each `TRUE` or `FALSE` verdict is shown with its quotes and links.

### Stage V. Evaluation

- [x] **V1. Core test set** (P0, L; depends on: F1)
  - Write the labelling rules
  - Collect 30 claims: 10 per verdict, at least 10 about recent events
  - Store the label, date and source of each claim
- [x] **V2. Independent labels** (P0, M; depends on: V1)
  - Both team members label every claim separately
  - Replace claims we disagree on, and report how many there were
- [x] **V3. Evaluation script** (P0, M; depends on: R3)
  - Run any system on a claim file, save each result, resume after a stop
  - Exclude fact-checking sites from search, so the agent cannot copy a published verdict
  - Use a separate cache, and record time and requests from the uncached run
  - Compute all metrics
- [x] **V4. Baseline without search** (P0, S; depends on: V3)
  - Same model, one call, no tools
- [x] **V5. Baseline with one search** (P1, S; depends on: V3)
  - Same model, one search, one call
- [ ] ~~**V6. Larger test set** (P1, L; depends on: V2)~~ **Cut** (DECISIONS.md, entry 55)
  - Add 21 claims, for a total of 51: 17 per verdict, at least 17 about recent events
  - Label them in the same way as V2
- [x] **V7. Prompt tuning** (P1, M; depends on: V3)
  - Done before the freeze, using only the 10 development claims
- [x] **V8. Freeze** (P0, S; depends on: V2, V3, V4)
  - Finish or cut V5, V6 and V7 first
  - Fix the agent code, prompt, limits and test set
- [x] **V9. Final run** (P0, M; depends on: V8)
  - Run the agent and every baseline we kept on the frozen test set
- [x] **V10. Analysis** (P0, M; depends on: V9)
  - Check up to 20 cited links by hand
  - Describe typical errors and write the results report

Baselines produce no quotes, so the verdict rules from section 2 do not apply to them.

A quota stop pauses the run, and it resumes later. Any other `ERROR` is retried once and then counts as a wrong answer.

If a bug in the agent is fixed after the freeze, the whole final run is repeated and this is reported.

#### What the test set size changes

Our proposal promises 50+ claims, so 51 is the target and 30 is the minimum. Any reduction is decided before the freeze, never after seeing results, and goes in `DECISIONS.md`.

| Metric | 51 claims | 30 claims | What we lose with 30 |
|---|---|---|---|
| Overall accuracy | ±11 points | ±14 points | Only a large gap to the baseline is convincing |
| Accuracy per verdict | 17 each, ±19 points | 10 each, ±25 points | One claim moves the score by 10 points. We report counts (such as 7 of 10) and do not rank the verdicts |
| Recent claims | 17, ±19 points | 10, ±25 points | Recent against older claims is only an illustration |
| Older claims | 34, ±13 points | 20, ±18 points | Same as above |
| Confusion matrix | Shows frequent mistakes | Examples only | No conclusions about rare mistakes |
| Link quality | Up to 20 links, ±18 points | Up to 20 links, ±18 points | Links come from fewer claims |
| Time, requests and tokens per claim | Good estimate | Usable estimate | Little |

Margins are approximate 95% intervals at 80% accuracy. Claims per verdict are small in both cases, so even with 51 claims we treat per-verdict results with caution.

| Final run | LLM requests, without retries |
|---|---|
| 51 claims, agent and two baselines | up to 408 |
| 51 claims, agent and one baseline | up to 357 |
| 30 claims, agent and two baselines | up to 240 |
| 30 claims, agent and one baseline | up to 210 |

**Expected result:** an honest comparison of the agent and at least one baseline.

**Done when:**
- the agent and every kept baseline have run on the same frozen test set;
- every metric is reported with the number of claims behind it;
- nothing was tuned after seeing test results.

### Stage D. Documentation and release

- [x] **D1. README** (P0, M; depends on: V10)
  - What the product does, setup, usage, results, limitations
  - Name all libraries, services and outside code
- [x] **D2. Process files** (P0, M; depends on: V10)
  - `REFLECTION.md`, 1 to 2 pages
  - Final check of `DECISIONS.md`, including where the coding agent was wrong
  - 3 to 5 key sessions in `agent-logs/`
- [x] **D3. Clean install** (P0, S; depends on: D1)
  - Follow the README in a new folder and a new environment
- [x] **D4. Release** (P0, S; depends on: D2, D3)
  - Run all tests and check the git history for keys
  - Tag `v1.0`
- [ ] **D5. Defense** (P0, M; depends on: D4)
  - Record a 2 to 3 minute backup video
  - Run the demo claims in advance, so they can be shown from the cache without a network
  - Rehearse a 5 minute demo and a 3 to 4 minute talk about the coding agent
  - Prepare each member for personal questions about the code and decisions

If stage U is kept, it is finished before D1.

**Expected result:** a release that is ready to grade and defend.

**Done when:** every item in section 5 is checked.

## 5. Working process and release checklist

### How the code is built

- Both team members can pick up any task, depending on availability and skills. No task is permanently assigned to a person.
- If another member is already working on the same files, agree with them first to avoid Git conflicts. Before starting work, pull the latest changes into your local branch.
- Code is written with the coding agent, inside the repository.
- A commit is made when a piece of work is finished and tested. No commits are made only for appearance. Each commit is made by the person who did the work.
- Code from any other person or source is reviewed, understood and tested before it is added, and named in the README.

### In the repository at `v1.0`

- [x] A claim can be checked end to end
- [x] The evaluation results include at least one baseline
- [x] All tests pass
- [x] The README works on a clean machine
- [x] `PLAN.md`, `AGENTS.md`, `DECISIONS.md` and `REFLECTION.md` are complete
- [x] `agent-logs/` has 3 to 5 real sessions with the coding agent
- [x] The history has commits from every member (course requirement)
- [x] No keys in the git history
- [x] Instructors can open the repository (if private, `unreal-kz` is added)

### Outside the repository

- [ ] The link to the `v1.0` commit is submitted
- [ ] A defense slot is booked
- [ ] The backup video is recorded and submitted
- [ ] Each member can explain their own part and how the whole system works

## 6. Risks

| Risk | Response |
|---|---|
| Real quotas are lower than expected | Found in F3, before any code; responses are in the F3 table |
| Quotas change during development | Cache, resume the run after the quota resets |
| The free model reasons poorly | Detect in F4 and R3, simplify the prompt, or agree on another free model |
| Sites block page reading | Use another source, never bypass protection |
| A page contains instructions for the agent | Page text is data, and only URLs from search can be opened |
| Quote is real but does not support the verdict | Manual link check in V10, reported as a limitation |
| We do not understand generated code | The task is not done until we can explain it |
| No network at the defense | Cached checks and the backup video |

## 7. Cut order

If development falls behind, we cut in this order:

| Order | Task | What remains |
|---|---|---|
| 1 | U3: visual polish | Plain Streamlit page |
| 2 | U2: agent steps on the page | The CLI still prints the steps |
| 3 | V5: baseline with one search | Baseline without search, as promised in the proposal |
| 4 | V7: prompt tuning | The first working prompt |
| 5 | V6: larger test set | 30 claims, with the weaker conclusions listed in stage V |
| 6 | U1: Streamlit page | Product shown through the CLI |

This list contains every P1 and P2 task. P0 tasks are never cut.
