# Foundry Crew

**A multi-agent pipeline that makes open-source projects Concentrate-compatible.** It finds popular open-source LLM projects, grades them, plans a first-class [Concentrate](https://concentrate.ai) integration for each, writes and verifies the patch, gets it reviewed, proves it works end to end, and keeps it working as upstream changes.

Built for Project 3b (multi-agent workflow) by Aditya Pawar. It grows out of my summer project [foundry](https://github.com/AdityaPawarr7/foundry).

**Live dashboard:** [foundry-crew.vercel.app](https://foundry-crew.vercel.app/), every run, version, patch and test, visualized.

| | |
|---|---|
| Agents | 10 (7 LLM, 3 code), every model call routed through Concentrate |
| Repos | 10 popular projects, including open-webui, dify, aider, crewAI and mem0 |
| Iterations | 5 versions plus a repeat run to measure noise |
| Best version (v5) | 10/10 patches pass every check; Judge score 7.2/10 (v1: 2.6) |
| End to end | 4 integrations proven to send real requests through Concentrate; 2 caught as broken |

**Contents:** [Design](#design) · [Implementation](#implementation) · [Test and evaluate](#test-and-evaluate) · [Refine and iterate](#refine-and-iterate) · [Summative evaluation](#summative-evaluation) · [Run it yourself](#run-it-yourself)

## Design

### The problem

Concentrate is an OpenAI-compatible LLM gateway: one API that routes to every major model. For a potential customer, the easiest way to adopt it is to find it already supported in the tools they use, like n8n, aider, crewAI or open-webui. If it isn't there, they have to build their own integration before they can even try it. Getting Concentrate added to these open-source projects as a first-class provider removes that barrier. It also builds credibility: being a named option in a popular project carries more weight than "you can probably point the OpenAI setting at our URL."

The catch is that every project wires LLM providers differently. Each integration means understanding a new codebase, finding where providers live, writing a change that fits the project's conventions, checking that nothing else broke, and keeping it working as the project keeps moving. Concentrate is a small team, and spending engineering hours on that one repo at a time doesn't scale.

### Why a single agent wasn't enough

This summer I tried a single-agent version of this ([foundry](https://github.com/AdityaPawarr7/foundry)): one Claude Code agent on a VM following a long playbook. It got the n8n integration done, but it needed me at every step, and at one point it told me the work was done when it wasn't. That's the core weakness of a single agent: the same agent that writes the change also decides whether the change is good, and it's biased toward saying yes.

A multi-agent pipeline fixes that by splitting the job:

- **Separation of powers.** The agent that writes a patch never approves it. A deterministic verifier checks the hard facts, a separate reviewer judges the patch, and an independent judge grades the final result.
- **The right model for each task.** Running everything through Concentrate means each agent can use a different model. Grading 40 repos from their GitHub metadata doesn't need a frontier model, so the Scout and Recon run on a small, cheap model. Writing code in an unfamiliar codebase does, so the Adapter and Reviewer get a stronger one, and the judge uses a different model family entirely so it isn't grading its own kind of work.
- **Focused context.** The Scout only needs metadata for dozens of repos; the Adapter needs the full text of three or four files. One agent holding both would either run out of context or lose focus.
- **Parallelism.** Ten repos run at once instead of one after another.

### What success looks like

The goal is a pipeline that runs on its own: it finds good projects, makes Concentrate a first-class provider in each, opens the pull requests, and keeps those integrations working as upstream changes, all visible on a monitoring dashboard. This project builds and measures every step of that except opening the pull requests, which I deliberately left to a human reviewer for now (see the summative evaluation).

## Implementation

### Breaking the mission into agents

The core idea is simple: one agent given one huge task ("make this project Concentrate-compatible") tends to cut corners and declare victory early. Splitting that mission into smaller subtasks, each with its own detailed instructions, inputs and definition of done, lets every agent actually finish its part. The split follows the phases of my original foundry playbook: understand the project, plan the change, make it, prove it works, and keep it working.

```
Discovery → Scout → Recon → Planner → Adapter ⇄ Verifier → Reviewer ─┐
                                         ↑___________________________│  (up to 3 rounds)
                                                                      ↓
                                                   Judge · Tester · Maintainer
```

| Agent | Kind | Model (v5) | Role |
|---|---|---|---|
| Discovery | Code | – | Searches GitHub for open-source LLM projects (41 candidates found) |
| Scout | LLM | Claude Haiku 4.5 | Grades every candidate on fit, effort, reach, license and activity, and picks which to attempt |
| Recon | LLM | Claude Haiku 4.5 | Reads the file tree and code, and finds where the project wires in LLM providers |
| Planner | LLM | Claude Sonnet 4.6 | Writes a plan for making Concentrate a first-class provider in *this* project: which files, what change, which checklist item each step satisfies |
| Adapter | LLM | Claude Sonnet 4.6 | Implements the plan as exact find-and-replace edits |
| Verifier | Code | – | Applies the edits to a clean checkout and checks: the edits apply, the syntax is valid, the Concentrate base URL is present, the key comes from an env var, no secret is hardcoded |
| Reviewer | LLM | Claude Sonnet 4.6 | Checks each plan step was done and runs a checklist; approves, or sends feedback back to the Adapter |
| Judge | LLM, outside the loop | GPT-5.4 | Grades the final patch on six criteria with a fixed rubric; used only to measure the system |
| Tester | LLM + code, outside the loop | Claude Sonnet 4.6 | Installs the patched project and proves a real request goes through Concentrate |
| Maintainer | Code + Adapter | – | Re-applies finished patches to the latest upstream code, repairs them if they broke, and tracks Concentrate's live model list |

Two design rules run through the table:

- **Code wherever an LLM isn't needed.** Discovery, the Verifier and the Maintainer's checks are plain code. A model can be talked into believing a patch works; `git apply` cannot. Where an LLM is involved, its output is checked by code before anything else trusts it.
- **The right model for each job.** Every call goes through Concentrate, so switching a model is a one-line change to the model name, with any model from around 30 providers available. Cheap, fast models do the reading and sorting; the stronger model writes and reviews code; and the Judge comes from a different model family, so it isn't grading work by its own kind of model.

### How the agents are specified

Each version of the system is a folder in `specs/` (`v1` to `v5`). It holds one prompt file per LLM agent plus a `config.json` that sets each agent's model, how many review rounds are allowed, and behavior switches (for example: keep the best patch instead of the last, show the Adapter its previous attempt, block approval until every plan step is done). Most changes between versions are spec changes. Where new code was needed (the Planner, the approval gate), it is switched on by a config flag, so older versions still run exactly as they did. That treats agent behavior like code: every change is a diff I can read, compare and roll back.

Every prompt follows the same structure:

1. **The role, tied to a playbook phase.** What this agent is responsible for, and what it is not.
2. **Ground truth.** The Concentrate facts (base URL, auth, endpoints, the live model list), stated so the agent doesn't guess or "correct" them.
3. **Rules.** Each rule was added only after a run trace showed a failure it would have prevented. For example, "copy the find text character-for-character" was added after anchors kept missing.
4. **A strict JSON output contract.** The orchestrator parses it; if the JSON is invalid, the agent is asked once to fix it, and the failure is logged.

The Judge's rubric lives separately in `eval/judge.md` and never changes between versions, so a spec change can't improve its own grade.

### Tracing and the dashboard

Every agent call, tool result, token count and decision is written to a trace (`runs/<id>/trace.json`), and every patch is saved as a diff. The dashboard (`dashboard.html`, also deployed on Vercel) is built from those traces. Right now it's a window onto finished runs. The goal is for it to become the seamless control panel for a pipeline that runs on its own: watching repos move through the stages live and seeing which integrations need attention.

## Test and evaluate

### Test setup

Every version of the system runs on the same 10 pinned repos, chosen because they are projects Concentrate's customers actually use, from small single-purpose tools to large platforms:

| Small | Large |
|---|---|
| TheR1D/shell_gpt, simonw/llm, assafelovic/gpt-researcher, gptme/gptme, kardolus/chatgpt-cli | open-webui/open-webui, langgenius/dify, Aider-AI/aider, crewAIInc/crewAI, mem0ai/mem0 |

Pinning the repos means a change in results comes from a change in the agents, not a change in the test set. The Scout still grades all 41 discovered candidates each run.

I measure the system four ways, from weakest to strongest evidence:

1. **Reviewer approvals:** what the system itself thinks it got right.
2. **Verifier checks:** whether the patch applies cleanly and passes the hard checks (syntax, base URL, key from an env var, no hardcoded secret).
3. **Judge score:** an independent 0-10 grade from a different model family, using a fixed rubric (correctness, minimality, idiomatic, usability, safety, first-class). A patch that fails verification scores 0.
4. **End-to-end test:** install the patched project and prove a real request goes through Concentrate. This is the measure I trust most, because it doesn't involve any model's opinion. It was added after v5 (see Iterate), so v1-v5 are compared on the first three.

I also track tokens and wall time. A full run on 10 repos takes 5-9 minutes, with repos processed in parallel.

### Baseline: v1

v1 was a shot in the dark: short role prompts, one retry, and only the first 6,000 characters of each file shown to the Adapter. The outcome:

| Approved | Pass all checks | Judge mean | Tokens | Time |
|---|---|---|---|---|
| 4/10 | 4/10 | 2.6 / 10 | 267k | 4.6 min |

Six of ten patches never made it past the Verifier. Reading the traces turned up three weaknesses:

1. **Retries made patches worse.** When a patch failed review, the Adapter tried again, but it wrote its round-2 edits as if its round-1 edits were still in the file. The Verifier resets the repo before every round, so those edits pointed at text that no longer existed and failed to apply. Patches that had passed in round 1 were thrown away.
2. **The Adapter was working half-blind.** Seeing only the first 6,000 characters of each file, it guessed at code it had never read, and the Verifier rejected edits whose "find" text didn't exist.
3. **The Reviewer rubber-stamped.** It approved aider at 8/10 while the independent Judge gave the same patch 4.2. In the pilot run it also flagged real Concentrate model names as "made up," because it didn't know Concentrate's model list. This was the single-agent problem from my summer project showing up again: an agent that says "done" when it isn't.

## Refine and iterate

Every version after v1 was written only after reading the previous version's traces. Each change targets a specific weakness I could point to. The table shows all five versions on the same 10 repos, plus a second run of v2 with identical settings to measure how much results vary by chance.

| Version | Approved | Pass all checks | Verified 1st try | Judge mean | Avg rounds | Tokens |
|---|---|---|---|---|---|---|
| v1 | 4/10 | 4/10 | 4/10 | 2.6 | 1.7 | 267k |
| v2 | **9/10** | **10/10** | 8/10 | 6.9 | 1.7 | 589k |
| v2 (repeat) | 7/10 | 10/10 | 9/10 | 7.1 | 1.9 | 637k |
| v3 | 8/10 | 9/10 | 7/10 | 6.5 | 2.0 | 874k |
| v4 | 6/10 | 8/10 | 8/10 | 5.6 | 1.6 | 925k |
| v5 | 8/10 | **10/10** | **9/10** | **7.2** | **1.4** | 792k |

### v1 → v2: make the retry loop work

Changes, one per weakness found in v1:

- **Retries:** the Adapter now sees its previous edits and is told the repo is reset between rounds. When an edit's anchor misses, the Verifier sends back the closest real lines from the file. The orchestrator keeps the best verified patch instead of the last one.
- **Half-blind Adapter:** file context went from 6,000 to 20,000 characters, and the Adapter gets Concentrate's live model list instead of guessing names.
- **Rubber-stamp Reviewer:** the Reviewer moved to a stronger model and got the Concentrate facts, the original files and an A-E checklist (wired in, correct, safe, idiomatic, discoverable).

**Effect:** the biggest jump of the project. Every patch passed verification (4/10 → 10/10), approvals went 4 → 9, and the Judge mean went 2.6 → 6.9. Because all the changes shipped together, I can't say which one mattered most, but the traces show retries now improving patches instead of destroying them.

### v2 → v3: aim higher

v2 patches mostly worked, but many just pointed the existing OpenAI setting at Concentrate. For credibility, Concentrate should be a **first-class** provider: a named option users can select, with its own key and model list. v3 also stopped relying on my hand-picked repo list. Changes:

- **Discovery:** GitHub search, which found 41 candidates, and a Scout that grades each on fit, effort, reach, license and activity.
- **Planner:** a new agent that writes a first-class integration plan before any code is written. The Reviewer now checks each plan step.

**Effect: worse.** Judge mean 6.5 and 48% more tokens. The traces showed why:

1. Plans pointed at files the Adapter had never been shown (gptme failed three rounds on a file that doesn't exist).
2. Bigger plans meant more edits, and more chances for one of them to miss.
3. The Reviewer still approved patches with plan steps marked "missing."

### v3 → v4: rein in the Planner

Changes: plan steps must point at files that exist (the others are dropped), plans are capped at 4 steps, the Adapter sees every file the plan touches, and approval is **blocked in code** unless every plan step is done. Scout and Recon moved back to the cheaper model.

**Effect: worse again.** Judge mean 5.6. The gate worked as intended, blocking an approval in chatgpt-cli. But dify crashed because the Adapter's output was cut off by its length limit, and the Planner took the easy route ("config-only") for shell_gpt and open-webui, which the Judge marked down on first-class.

### v4 → v5: fix what v4 exposed

Changes: the Adapter's output limit doubled (8k → 16k tokens); the Planner must plan a first-class integration whenever the project has any provider system; and the Reviewer must trace a registered provider name all the way to the code that sends the request. mem0 and aider had registered a "concentrate" name that nothing actually used.

**Effect:** the best version. 10/10 pass every check, 9/10 on the first try, the fewest rounds, and the highest Judge mean (7.2), with 14% fewer tokens than v4. v5 came out on top, slightly ahead of v2's two runs (6.9 and 7.1), while also adding discovery, planning and maintenance. I stopped at v5 because it was enough for this project: it does everything I set out to build and scores the best.

### Keeping integrations fresh

The Maintainer checked v5's patches against the latest upstream code: all 10 still applied. To test the repair path, it then deliberately rewrote the lines each patch depends on. That broke 5 of the 10 patches, and the Adapter repaired all 5 on the first try.

### Testing the evaluation itself

Two things from the final round changed how I read the numbers above.

**A bug in my own measurement.** When I built the end-to-end test, simonw/llm's patch failed because a file the Adapter had created was missing from the saved patch. The cause was my tool code: it kept only the last 4,000 characters of a command's output, so every saved diff over about 4 KB was cut off. Thirty of 59 saved patches were affected, and the Reviewer and Judge had been grading fragments. I fixed it, rebuilt every patch from the Adapter's recorded edits, and re-ran the Judge on all of them. Every Judge number in this README is the corrected one.

**The end-to-end test.** A new Tester agent installs each patched project and sends it one question (47 × 89) twice: once with a **bad** Concentrate key, which must fail, and once with the real key and a deliberately broken OpenAI key, which must answer 4183. Passing both proves the request really went through Concentrate.

| Result | Repos |
|---|---|
| Works end to end | simonw/llm, crewAI, mem0, shell_gpt (confirmed by hand) |
| Broken | dify (imports a module Dify has since removed), aider (the new `concentrate/` prefix never reaches Concentrate) |
| Not proven | gptme, gpt-researcher (the Tester couldn't drive their code), chatgpt-cli (needs a newer Go), open-webui (too heavy to install) |

The Reviewer had approved both broken patches, and the Judge rated them mediocre (6.0 and 5.8) rather than broken. I see this as part of the learning process: reviewing code, even with a strong model and a good checklist, is not the same as running it. It also showed the Tester is an agent with its own failure modes. It needed three fixes during testing, and some of its "not proven" results are its own fault, not the patch's. The test also caught a real security issue: the shell_gpt patch saves the Concentrate key in plain text in the user's config file.

## Summative evaluation

Where an external reviewer is likely to push back, and how I'd respond:

| Critique | My response |
|---|---|
| **"An LLM judging LLM output proves nothing."** | Agreed, which is why the Judge is never the final word. It's a different model family with a fixed rubric, the hard checks are plain code, and the end-to-end test involves no model's opinion at all. Even so, the end-to-end test caught two broken patches the Judge only rated mediocre. A human stays in the loop before anything goes upstream. |
| **"Your gains after v2 are just noise."** | The v1 → v2 jump (2.6 → 6.9) is far outside any noise. After that, the differences are smaller, and I ran v2 twice to show how big the noise is. Iterating isn't only about the score going up: v3 and v4 taught me what breaks when you ask for more, and v5 used those lessons to come out on top while adding planning, discovery and maintenance. |
| **"The Reviewer is still too lenient."** | Could be. It approved dify and aider, which turned out to be broken. Prompting it to be stricter helped less than enforcing rules in code (the v4 approval gate). The next step is making the end-to-end test the approval gate. |
| **"You hand-picked the repos."** | Intentionally. These are the most popular projects in the space and the ones Concentrate's customers actually use, so they're the ones that matter. Discovery also finds candidates on its own (41 from GitHub), and the Scout grades all of them each run. |
| **"A single agent with tools could do this."** | It could, but with a much higher chance of hallucinating success. My summer version was exactly that, and it told me it was done when it wasn't. Splitting the work means the agent writing a patch never gets to approve it. |
| **"These patches would never be merged upstream."** | Some wouldn't as-is. The shell_gpt patch, for example, saves the Concentrate key to a plain-text config file. shell_gpt already stores OpenAI keys the same way, but copying a key from an environment variable onto disk goes further and would rightly be rejected. That's why the pipeline stops before opening PRs: a human reviews each diff first. |
| **"The drift test was simulated."** | The real upstream check ran too, and all 10 patches still applied. Upstream just didn't change during testing. The simulation breaks exactly the lines each patch depends on, which is the hardest case. The Maintainer is built to run on a schedule and catch real drift. |
| **"It costs too much."** | About 80k tokens per integration in v5. The alternative is engineering hours from a small team, per project, plus keeping each integration up to date. Every integration that lands puts Concentrate in front of a project's whole user base, so the return on investment isn't close. |

### What I'd do next

- Make the end-to-end test the approval gate, so nothing is approved until it has answered a real request through Concentrate.
- Teach the Planner each project's security conventions, so keys never get written to disk.
- Open draft PRs automatically once a human signs off, and run the Maintainer on a schedule.
- Run each version several times on more repos, to tell real improvements from noise.

## Run it yourself

Python 3.10+ standard library and `git`; nothing else to install.

```bash
echo 'CONCENTRATE_API_KEY=...' > .env
python3 -m crew run --spec specs/v5 --pin "$(cat .pinned_repos)"   # full pipeline on the 10 repos
python3 -m crew e2e                                                # Tester: install + real request per patch
python3 -m crew sync                                               # Maintainer: check patches against upstream
python3 -m crew sync --simulate-drift                              # Maintainer: exercise the repair path
python3 -m crew rejudge                                            # rebuild full diffs and re-run the Judge
python3 -m crew dashboard                                          # rebuild dashboard.html and index.html
```

## Repo layout

| Path | What's there |
|---|---|
| `crew/` | Orchestrator, agents, discovery, tester, maintainer, tools, Concentrate client, trace logger, dashboard builder |
| `specs/v1` … `specs/v5` | Each version's agent prompts plus `config.json` (models, rounds, behavior flags) |
| `eval/` | The fixed Judge rubric and the Tester's instructions |
| `runs/<id>/` | Full trace (`trace.json`) and patches for every run; `patches_truncated/` keeps the pre-fix diffs |
| `runs/e2e/`, `runs/maintenance/`, `runs/rejudge/` | End-to-end tests, Maintainer checks and the re-grading log |
| `runs_pilot/` | The first 5-repo pilot runs |
| `logs/` | Console logs of each run |
| `dashboard.html`, `index.html` | The self-contained dashboard (deployed on Vercel) |
