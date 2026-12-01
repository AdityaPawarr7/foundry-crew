# Foundry Crew: Project 3b report

A multi-agent system that finds open-source LLM projects, grades them, plans a first-class
[Concentrate](https://concentrate.ai) integration, writes and verifies the patch, gets it reviewed,
and keeps the finished integrations up to date. Every number below comes from the traces in
`runs/` and is visualized in `dashboard.html`.

## 1. Design

**Problem.** Concentrate is an OpenAI-compatible LLM gateway. Getting a project to support it
means the same chain every time: find a project worth integrating, understand how *that* project
models LLM providers, decide what a proper integration looks like there, edit the right files
without breaking anything, prove the edit is sane, and keep it working as upstream moves. My
summer project [foundry](https://github.com/AdityaPawarr7/foundry) did this by hand with one
Claude Code agent following a long playbook. That worked for one repo (n8n) at a time and needed
a human at every gate.

**Why multiple agents instead of one.**

| Reason | What it means here |
|---|---|
| Different jobs need different context | The Scout needs metadata for 40+ repos and no code; the Adapter needs the full text of 3-4 files and no metadata. One agent holding both overflows or gets distracted. |
| Different jobs need different tools | Verification is deterministic (apply edits, parse syntax, grep for secrets). Giving that to a tool agent instead of an LLM makes it impossible to talk the checks into passing. |
| Separation of powers | The agent that writes a patch should not be the one that approves it. Self-review was the main failure in the original single-agent playbook. |
| An independent measurement | The Judge uses a different model family (GPT) and a fixed rubric that never changes between versions, so a spec change can't grade its own homework. |
| Parallelism | Ten repos run concurrently; a single agent would serialise them. |
| Cost control | Cheap models do cheap jobs (Haiku grades and maps repos), the strong model writes code. |

## 2. Implementation

### Agents

| Agent | Kind | Input | Output |
|---|---|---|---|
| Discovery | Tool | GitHub search queries | ~40 candidate repos with metadata |
| Scout | LLM | Candidate metadata | Rubric grade per repo (fit, effort, reach, license, activity) and go / no-go |
| Recon | LLM | File tree, grep hits for provider seams, key files | Stack, strategy, the 3-4 files where providers live |
| Planner (v3+) | LLM | Recon + those files + live model list | First-class plan: steps tied to files and checklist items FC1-FC6 |
| Adapter | LLM | Plan + full files (+ feedback and its previous edits on retries) | Exact find/replace edits |
| Verifier | Tool | Edits | Applies them to a clean checkout; checks edits apply, syntax, base URL, key from env, no hardcoded secret |
| Reviewer | LLM | Plan, diff, original files, verifier report | Plan coverage, A-F checklist, score, approve / revise + feedback |
| Judge | LLM, outside the loop | Final diff | Six 0-10 scores (correctness, minimality, idiomatic, usability, safety, first_class) |
| Tester | LLM + tools, outside the loop | A finished patch | Installs the project and proves (or disproves) that a real request goes through Concentrate (§6) |
| Maintainer | Tool + Adapter | A finished run | Re-clones upstream, re-applies each patch, repairs with the Adapter if it broke, diffs Concentrate's model list |

The Adapter → Verifier → Reviewer loop repeats up to `max_rounds`, feeding failures back.

### How the agents are specified

Each version is a folder under `specs/` containing one prompt file per LLM agent plus a
`config.json` that sets the models, the number of rounds and behaviour flags (for example
`keep_best`, `verifier_hints`, `planner`, `require_plan_coverage`). Changing the system means
writing a new folder; the code reads whatever version it is pointed at, so every iteration is a
diffable artifact. The Judge's rubric lives separately in `eval/judge.md` and is never edited
between versions.

My process for writing each spec: start from the playbook phase the agent owns, state the
Concentrate facts as ground truth, define the exact JSON the agent must return, and add a rule
only when a trace showed a failure that the rule would have prevented.

## 3. Test and evaluate

Every version ran on the same 10 pinned repos: 5 small ones (shell_gpt, simonw/llm,
gpt-researcher, gptme, chatgpt-cli) and 5 large ones (open-webui, dify, aider, crewAI, mem0).
Measures: approvals, Verifier pass rate, the Judge's mean score (a patch that fails verification
scores 0), the Judge's `first_class` score, tokens and wall time.

### Results across versions

Judge scores below are from complete diffs (see §6: an evaluation bug was found and fixed after
v5, and every run was re-graded).

| Version | Approved | Pass all checks | Verified 1st try | Judge mean | First-class | Avg rounds | Tokens | Wall time |
|---|---|---|---|---|---|---|---|---|
| v1 | 4/10 | 4/10 | 4/10 | 2.6 | 2.7 | 1.7 | 267k | 4.6 min |
| v2 | **9/10** | **10/10** | 8/10 | 6.9 | 6.4 | 1.7 | 589k | 7.6 min |
| v2 (repeat) | 7/10 | 10/10 | 9/10 | 7.1 | 6.4 | 1.9 | 637k | 6.4 min |
| v3 | 8/10 | 9/10 | 7/10 | 6.5 | 6.1 | 2.0 | 874k | 9.1 min |
| v4 | 6/10 | 8/10 | 8/10 | 5.6 | 4.5 | 1.6 | 925k | 8.3 min |
| v5 | 8/10 | **10/10** | **9/10** | **7.2** | 6.4 | **1.4** | 792k | 7.4 min |

The Maintainer then checked the v5 run twice. A real upstream check found all 10 patches still
apply to upstream HEAD. A simulated-drift check (the lines each patch anchors on were rewritten
first) broke 5 of the 10 patches, and the Adapter repaired all 5 in one round each.

## 4. Refine and iterate

Each version was written only after reading the previous version's traces.

### v1 → v2: make the retry loop work (the big win)

Weaknesses found in v1:

1. **Retries made patches worse.** The Adapter's round-2 edits assumed its round-1 edits were
   still in the file, but the Verifier resets the repo every round, so the anchors no longer
   matched. 6 of 10 repos ended in `verify_failed`, including ones that had passed in round 1.
2. **The Adapter could not see enough of the file.** At 6,000 characters per file it guessed at
   anchor text it had never seen.
3. **The Reviewer was lenient and uninformed.** It approved aider at 8/10 while the Judge gave 4.2,
   and in the pilot run it flagged real Concentrate model names as fabricated.

Changes: the Adapter is shown its previous edits and told the repo resets; the Verifier returns
the closest real lines when an anchor misses; the orchestrator keeps the best verified round
instead of the last; 20,000 characters of context; the live Concentrate model list; and a
Sonnet Reviewer with Concentrate facts, the original files and an A-E checklist.

Effect: every patch passed verification (4/10 → 10/10), approvals 4 → 9, Judge mean 2.6 → 6.9.

### v2 → v3: from "works" to "first-class", plus discovery

Goal change rather than bug fix: find projects on its own and make Concentrate a named provider
instead of a base-URL override. Added Discovery (GitHub search, 41 repos found), a rubric Scout,
and the Planner with checklist FC1-FC6; the Reviewer now scores plan coverage.

Effect: no improvement. Judge mean 6.5, first-class 6.1, tokens +48%. The traces showed why:

1. Plans referenced files the Adapter had never been shown (gptme failed 3 rounds on
   `gptme/llm/models.py: file not found`).
2. Bigger plans meant more edits and more chances for an anchor to miss.
3. The Reviewer approved with plan steps still marked partial or missing (crewAI approved with S6
   missing).

### v3 → v4: constrain the Planner, gate approval in code

Changes: plan steps must point at files that exist (others are dropped); at most 4 steps; the
Adapter is shown every file the plan touches; approval is blocked in code unless every plan step
is `done`; Scout and Recon moved back to Haiku.

Effect: worse. Judge mean 5.6. The gate did block approvals (chatgpt-cli), but dify crashed when
the Adapter's JSON was cut off by its output limit, and the Planner chose `config_only` for
shell_gpt and open-webui, which the Judge marked low on first_class.

### v4 → v5: fix what v4 exposed

Changes: Adapter output budget 8k → 16k tokens; the Planner must plan first-class whenever the
project has any provider abstraction; the Reviewer must trace a registered provider name through
to the client that sends the request (mem0 and aider had registered names nothing used).

Effect: the best and most reliable version. 10/10 pass every check, 9/10 on the first try, the
fewest rounds (1.4), the highest Judge mean (7.2), with 14% fewer tokens than v4.

### Is v5 better than v2? Not by more than the noise.

I ran v2 a second time with identical specs. The two v2 runs scored 6.9 and 7.1 (approvals 9 and
7), and the same repo's score moved by 1.0 point on average between them (up to 3.3 for dify).
Re-grading identical diffs showed the Judge alone varies by about 0.3. So:

- **v1 → v2 is a real, large improvement**, far outside the noise on every measure.
- **v5 is the best configuration, but only slightly**: 7.2 against v2's 6.9-7.1. It is more
  reliable (first-try verification, fewer rounds) and adds discovery, planning and maintenance,
  at about 35% more tokens than v2.
- **v3 and v4 were genuine regressions** that the traces explained and v5 fixed.
- To separate v5 from v2 with confidence, each version would need several runs on more repos.

## 5. Summative evaluation: likely critiques and my responses

| Critique | Response |
|---|---|
| "An LLM judging LLM output proves nothing." | Fair, which is why §6 adds an end-to-end test that installs each patched project and sends a real request through it. That test disagrees with the Judge on two repos (dify, aider), which is exactly why it was worth adding. The hard checks (edits apply, syntax, base URL, key handling, no secrets) come from deterministic tools, and the Judge is a different model family with a fixed rubric. |
| "Your gains after v2 are noise." | Mostly agreed, and the repeat run is what lets me say so. v1 → v2 is not noise. |
| "The Reviewer is too lenient." | Yes. In every version it scored approved patches 1-2 points above the Judge, it approved dify and aider in v5 although neither works end to end, and it rejected mem0 and gptme although mem0 works. Coding the plan-coverage gate in the orchestrator (v4) was more effective than prompting. The next step is to make the end-to-end test the approval gate. |
| "You hand-picked the repos." | The first 5 were hand-picked; v3 added GitHub discovery, which found 25 more of the 41 candidates. The 10 used for comparison are pinned so versions are comparable; the Scout still grades all 41 each run. |
| "A single agent with tools could do this." | My original foundry setup was exactly that, and it needed a human at every gate because the agent that wrote the patch also decided it was done. Here the checks that matter are done by tool agents that cannot be argued with, and the v1 → v2 jump came from improving the hand-offs between agents (feedback, previous edits, keep-best). |
| "These patches would never be merged upstream." | Some would need work, and one (shell_gpt) writes the API key into a plaintext config file, which a maintainer would reject. The pipeline opens nothing upstream; a human reviews each diff first, as in the original foundry playbook. |
| "Simulated drift is not real drift." | True. The real upstream check ran too (10/10 fresh), but upstream did not change during the day. The simulation rewrites exactly the lines a patch depends on, which is the hard case. `python3 -m crew sync` can run on a schedule to catch real drift. |
| "It costs too much." | v5 used about 790k tokens for 10 repos, roughly 80k per integration, all routed through Concentrate. v2 gets close to the same quality for about 590k. |
| "Licensing." | The Scout scores license; repos without one get 2/10 and are usually rejected. |

## 6. Testing the evaluation itself

### A bug in the measurement

While building the end-to-end test, simonw/llm's v5 patch failed with
`No module named 'llm.default_plugins.concentrate_models'`. The Adapter had created that file; the
**stored patch** had lost it. The cause was in my tool code: the shell helper kept only the last
4,000 characters of output, so every diff over ~4 KB was cut off. 30 of 59 stored patches were
truncated, and the Reviewer and Judge had been grading those fragments. Bigger patches (v3-v5,
with plans) were hit hardest.

Fix: complete diffs are stored, and model inputs are capped explicitly at 40,000 characters. The
Adapter's edits were recorded in full in every trace, so `python3 -m crew rejudge` rebuilt every
verified patch and re-ran only the Judge. Reviewer decisions inside the original runs could not be
replayed and stand as they were. All Judge numbers in this report are the re-graded ones; the old
scores and truncated patches are kept in each trace (`judge_score_truncated`) and in
`runs/*/patches_truncated/`.

### End-to-end test (Tester agent)

A tenth agent, the **Tester**, reads each patched project's README, packaging files, diff and
enable notes, and writes an install command and a smoke command that sends one prompt through the
project's new Concentrate path. Tools run it in a clean environment twice: with a **bad**
Concentrate key (must fail) and with the real key while `OPENAI_API_KEY` is deliberately invalid
(must answer 47 × 89 = 4183). Passing both proves the request went through Concentrate.

Results for the v5 patches:

| Repo | Reviewer | Judge | End-to-end | What happened |
|---|---|---|---|---|
| simonw/llm | approved | 8.7 | **works** | `llm -m concentrate/auto` answers; bad key → 401 |
| crewAI | approved | 7.7 | **works** | `LLM('concentrate/auto').call(...)` answers; bad key → 401 |
| mem0 | rejected | 5.2 | **works** | `ConcentrateLLM` answers; bad key → 401 |
| shell_gpt | approved | 7.2 | **works** (manual) | `USE_CONCENTRATE=true sgpt` answers 4183, bad key → 401. The automated control was fooled by shell_gpt's on-disk response cache. **Also found:** the patch writes `CONCENTRATE_API_KEY` into `~/.config/shell_gpt/.sgptrc` in plain text. |
| langgenius/dify | approved | 6.0 | **broken** | The patch imports `core.model_runtime.model_providers.openai_api_compatible`, which no longer exists in Dify (providers moved to plugins). Every LLM check missed this. |
| Aider-AI/aider | approved | 5.8 | **broken** | litellm rejects `concentrate/auto`: the new prefix is never routed to Concentrate. |
| gptme | rejected | 8.8 | not proven | The Tester could not drive gptme's API (wrong call signatures, then a missing dependency). |
| gpt-researcher | approved | 8.5 | not proven | The Tester tried to stub the package's heavy imports and failed. |
| chatgpt-cli | approved | 7.2 | not proven | Needs Go 1.25; the sandbox had 1.24 and the Tester pinned the local toolchain. |
| open-webui | approved | 6.7 | skipped | Needs ~80 ML dependencies and a running server. |

So 4 of 10 patches are proven to work end to end, 2 are proven broken although the Reviewer
approved them, and 4 are untested. Lessons:

- **Execution beats review.** The two broken patches were approved by the Reviewer and scored
  5.8-6.0 by the Judge, i.e. "mediocre", not "broken". Only running them showed the truth.
- **The Tester is itself an unreliable agent.** It needed three refinements during this session
  (an arithmetic answer instead of "repeat this phrase", which one model refused; a fresh home
  directory per run so a saved config can't leak the real key into the control run; running the
  control first and disabling caches), and its failures on gptme and gpt-researcher are its own,
  not the patches'. Telling those apart still needs a human reading the trace.

## Reproduce

```bash
echo 'CONCENTRATE_API_KEY=...' > .env
python3 -m crew run --spec specs/v5 --pin "$(cat .pinned_repos)"
python3 -m crew sync                      # real upstream check
python3 -m crew sync --simulate-drift     # exercise the repair path
python3 -m crew rejudge                   # rebuild full diffs, re-run the Judge
python3 -m crew e2e                       # Tester: install + real request through each patch
python3 -m crew dashboard
```
