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



## REFLECTION (Aidos)

### What I delegated
- I delegated planning and technical development to AI agents: analysing the requirements, designing the architecture, writing the project documents (PLAN.md, AGENTS.md, DECISIONS.md) and the Python code (agent loop, search, page reading, quote check, CLI, Streamlit interface, tests, evaluation tools). The agents also helped find and fix errors, run tests and explain the code. They worked from an approved plan and did not make major architectural decisions without our agreement.
- I took responsibility myself for choosing and checking the free services, creating and storing the API keys safely, controlling costs and limits, the independent labelling of the test claims by both of us, checking the results and the quality of the code, and preparing this file. Our main responsibility was to understand the system, check what the agents produce and be ready to explain the project ourselves at the defense.

### Where the agent failed
- In the draft of DECISIONS.md entry 57 the coding agent wrote that after commit 09c1c40 only CSV files and documents had changed, but app.py and the tests had changed too. It had not checked the commit history. The mistake was caught while the draft was reviewed, before the commit, and the entry was corrected.
- The assistant in my planning chat declared the label comparison (V2) finished with no disagreements, but my partner had also replaced T27 and T30. It had explained the extra lines in the diff without checking them. The coding agent found the mismatch when it checked entry 56 against the repository.
- The same assistant told me to check the quotes in the label table, and I wrote them in my own words. The quotes must be copied word for word from the page, so I had to redo them.

### What I would do differently
- Make fewer, more meaningful commits instead of many small ones.
- Check Git diffs and commit history before accepting an agent's description of changes.
- Give agents more specific tasks and ask them to show the actual evidence for their conclusions, not only summaries.
- Keep better records of important agent sessions from the beginning, so that decisions, mistakes and corrections are easier to document.
- Spend more time reviewing generated code and understanding how the parts of the system work before moving to the next task.

### What I think of the tools
- The tools are very good, useful and convenient. They helped us work faster, understand technical concepts, prepare documentation and implement parts of the project that would have taken us longer to develop alone.
- However, AI agents should be treated as assistants, not as completely reliable developers. They can misunderstand requirements, overlook changes or give incorrect explanations. Human review is still necessary, especially for testing, evaluation and decisions that affect the final results.
- Overall, using AI agents was a valuable experience. The quality of the result depends not only on the model, but also on how clearly the tasks are defined, how carefully the output is checked and how well we understand the work.