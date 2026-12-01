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

| Version | Approved | Pass all checks | Verified 1st try | Judge mean | First-class | Avg rounds | Tokens | Wall time |
|---|---|---|---|---|---|---|---|---|
| v1 | 4/10 | 4/10 | 4/10 | 2.9 | 3.0 | 1.7 | 267k | 4.6 min |
| v2 | **9/10** | **10/10** | 8/10 | **7.5** | **7.0** | 1.7 | 589k | 7.6 min |
| v2 (repeat) | 7/10 | 10/10 | 9/10 | 6.6 | 6.2 | 1.9 | 637k | 6.4 min |
| v3 | 8/10 | 9/10 | 7/10 | 6.4 | 5.9 | 2.0 | 874k | 9.1 min |
| v4 | 6/10 | 8/10 | 8/10 | 5.7 | 5.0 | 1.6 | 925k | 8.3 min |
| v5 | 8/10 | **10/10** | **9/10** | 6.9 | 6.5 | **1.4** | 792k | 7.4 min |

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
3. **The Reviewer was lenient and uninformed.** It approved aider at 8/10 while the Judge gave 4.0,
   and in the pilot run it flagged real Concentrate model names as fabricated.

Changes: the Adapter is shown its previous edits and told the repo resets; the Verifier returns
the closest real lines when an anchor misses; the orchestrator keeps the best verified round
instead of the last; 20,000 characters of context; the live Concentrate model list; and a
Sonnet Reviewer with Concentrate facts, the original files and an A-E checklist.

Effect: every patch passed verification (4/10 → 10/10), approvals 4 → 9, Judge mean 2.9 → 7.5.

### v2 → v3: from "works" to "first-class", plus discovery

Goal change rather than bug fix: find projects on its own and make Concentrate a named provider
instead of a base-URL override. Added Discovery (GitHub search, 41 repos found), a rubric Scout,
and the Planner with checklist FC1-FC6; the Reviewer now scores plan coverage.

Effect: no improvement. Judge mean 6.4, first-class 5.9, tokens +48%. The traces showed why:

1. Plans referenced files the Adapter had never been shown (gptme failed 3 rounds on
   `gptme/llm/models.py: file not found`).
2. Bigger plans meant more edits and more chances for an anchor to miss (patches grew from 52 to
   67 changed lines on average).
3. The Reviewer approved with plan steps still marked partial or missing (crewAI approved with S6
   missing).

### v3 → v4: constrain the Planner, gate approval in code

Changes: plan steps must point at files that exist (others are dropped); at most 4 steps; the
Adapter is shown every file the plan touches; approval is blocked in code unless every plan step
is `done`; Scout and Recon moved back to Haiku.

Effect: worse. Judge mean 5.7. The gate did block approvals (chatgpt-cli), but dify crashed when
the Adapter's JSON was cut off by the output limit, and the Planner chose `config_only` for
shell_gpt and open-webui, which the Judge marked 3-4 on first_class.

### v4 → v5: fix what v4 exposed

Changes: Adapter output budget 8k → 16k tokens; the Planner must plan first-class whenever the
project has any provider abstraction; the Reviewer must trace a registered provider name through
to the client that sends the request (mem0 and aider had registered names nothing used).

Effect: the most reliable version. 10/10 pass every check, 9/10 on the first try, the fewest
rounds (1.4), and Judge mean back up to 6.9 with 14% fewer tokens than v4.

### Is v5 better than v2? Not measurably.

I ran v2 a second time with identical specs to measure noise. The two v2 runs differ by 0.8 in
Judge mean and 2 in approvals, and a single repo's score moved by 1.5 points on average
(mem0: 7.8 vs 3.7). Every version from v2 on falls inside that band. So the honest conclusion:

- **v1 → v2 is a real, large improvement.** It is far outside the noise on every measure.
- **v3-v5 bought capability, not score.** Discovery, rubric grading, planning and maintenance
  work and are visible in the traces, and v5 is the most reliable at verification, but the
  Judge's quality score did not move beyond noise and token costs rose 34-57% over v2.
- **To claim more, the next step is several runs per version** and a larger repo set.

I stopped iterating at v5 because it meets the bar I set (every patch verifies, first-class plans
for 9/10 repos, maintenance proven) and further spec changes could not be distinguished from noise
with one run each.

## 5. Summative evaluation: likely critiques and my responses

| Critique | Response |
|---|---|
| "An LLM judging LLM output proves nothing." | Partly fair. Mitigations: the Judge is a different model family from every agent in the loop, its rubric is fixed and versioned separately, and the hard pass/fail facts (edits apply, syntax, base URL, key handling, no secrets) come from deterministic tools, not a model. What is missing is an execution test: building each project and sending one real request through Concentrate. That is the next thing I would add. |
| "Your gains after v2 are noise." | Agreed, and the report says so. The repeat run is what lets me say it. |
| "The Reviewer is still too lenient." | Yes. In every version it scored approved patches 1-2 points higher than the Judge did (v5: +1.9), and in most versions at least one approved patch scored under 6 with the Judge. Coding the plan-coverage gate in the orchestrator (v4) was the most effective fix; prompting alone was not. A next step is to make the Judge's score the approval gate, at the cost of independence. |
| "You hand-picked the repos." | The first 5 were hand-picked; v3 added GitHub discovery, which found 25 more of the 41 candidates. The 10 used for comparison are pinned so versions are comparable; the Scout still grades all 41 each run. |
| "A single agent with tools could do this." | My original foundry setup was exactly that, and it needed a human at every gate because the agent that wrote the patch also decided it was done. Here the checks that matter are done by a tool agent that cannot be argued with, and the v1 → v2 jump came from improving the hand-offs between agents (feedback, previous edits, keep-best). A single agent would also serialise 10 repos that run in parallel here. |
| "These patches would never be merged upstream." | Some would need work; the Judge's minimality and idiomatic scores (mean 7.4 and 6.5 in v5) say the same. The pipeline opens nothing upstream; a human reviews each diff first, as in the original foundry playbook. |
| "Simulated drift is not real drift." | True. The real upstream check ran too (10/10 fresh), but upstream did not change during the day. The simulation rewrites exactly the lines a patch depends on, which is the hard case. `python3 -m crew sync` can run on a schedule to catch real drift. |
| "It costs too much." | v5 used about 790k tokens for 10 repos, roughly 80k per integration, all routed through Concentrate. v2 got the same quality for about 590k, so for cost alone v2 is the better configuration. |
| "Licensing." | The Scout scores license; repos without one get 2/10 and are usually rejected. |

## Reproduce

```bash
echo 'CONCENTRATE_API_KEY=...' > .env
python3 -m crew run --spec specs/v5 --pin "$(cat .pinned_repos)"
python3 -m crew sync                      # real upstream check
python3 -m crew sync --simulate-drift     # exercise the repair path
python3 -m crew dashboard
```

