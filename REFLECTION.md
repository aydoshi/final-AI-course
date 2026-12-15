# REFLECTION (Eldos) - DRAFT, edit until it sounds like you

## What I delegated
- Test set (V1): I owned the 30 test claims. My partner and I picked and labelled the claims ourselves; the agent only helped with the labelling rules, the file format and checks.
- Label agreement (V2): the agent computed agreement between my labels and my partner's (27 of 30, kappa 0.84). We then decided together which claims to replace.
- Evaluation (V9, V10): the agent helped run and check the final runs against `run_eval metrics`, write the README results and the error analysis. I checked 10 links by hand myself.
- Git: I made every commit myself in PowerShell. The agent gave me the exact commands.

## Where the agent failed
- On 12 Dec a Claude thread committed the README skeleton (38f7030) on its own, although I make all commits myself. I objected, and the rule was kept after that.
- In the E1 plan the coding agent proposed reading redirects from httpx `response.next_request`. A test showed httpx silently re-encodes a malformed `Location`, so a bad URL would pass our check. The code now reads the raw header (DECISIONS.md, E1 entry).
- The first plan had the final evaluation run depending on tasks the same plan allowed us to cut. We noticed it when checking dependencies (DECISIONS.md, Planning errors).
- In the analysis the agent first listed a correct verdict (T16) as an error; I noticed it while reading the diff and it was fixed before the commit.

## What I would do differently
- Put the commit rule and the labelling rules into AGENTS.md on day one.
- Start the test set earlier, so the final runs and the link check do not happen at night.
- Check every number the agent reports against the command output before it goes into the README.

## What I think of the tools
- Helpful for rules, formats, checks and second-pair-of-eyes review of my labels and diffs.
- Not reliable alone: it sometimes acted outside the task, and it needed a human to confirm numbers and to make decisions that change the plan.
- Our result is honest and modest: the agent is not clearly better than one search (20 and 24 of 30 against 22 for the baseline). I would say the same about the tools: useful, but only with a person who checks.
