# Foundry Crew

A multi-agent pipeline that **finds** open-source LLM projects, **grades** them, **plans** a
first-class [Concentrate](https://concentrate.ai) provider for each, **builds and verifies** the
patch, gets it **reviewed**, and **keeps it up to date** as upstream changes. It grew out of
[foundry](https://github.com/AdityaPawarr7/foundry) and automates that project's agent playbook.

Built for Project 3b (Multi-agent workflow). The write-up is in **[REPORT.md](REPORT.md)**;
open **`dashboard.html`** to explore every run.

## Agents

| Agent | Kind | Role |
|---|---|---|
| Discovery | Tool | Searches GitHub for candidate LLM projects |
| Scout | LLM | Grades each candidate on fit, effort, reach, license and activity; go / no-go |
| Recon | LLM | Maps the stack and finds where LLM providers are wired in |
| Planner | LLM | Writes a first-class integration plan (named provider, own key, model list, docs, non-breaking) |
| Adapter | LLM | Implements the plan as exact find/replace edits |
| Verifier | Tool | Applies the edits; checks syntax, base URL, env-var key, no hardcoded secrets |
| Reviewer | LLM | Checks plan coverage and an A-F checklist; approves or sends feedback (loops) |
| Judge | LLM, outside the loop | Independent grade: fixed rubric, different model family, same for every version |
| Maintainer | Tool + Adapter | Re-applies finished patches to the latest upstream, repairs them if they broke, tracks Concentrate's model list |
| Tester | LLM + tools | Installs each patched project and proves a real request goes through Concentrate (bad-key control + invalid OpenAI key) |

Every model call goes through Concentrate itself.

## Results (10 pinned repos)

| | v1 | v2 | v3 | v4 | v5 |
|---|---|---|---|---|---|
| Approved | 4 | 9 | 8 | 6 | 8 |
| Pass all checks | 4 | 10 | 9 | 8 | 10 |
| Judge mean (0-10) | 2.6 | 6.9 | 6.5 | 5.6 | 7.2 |

v1 → v2 is the real gain; a repeat run of v2 (7.1) shows v5's lead is small. End-to-end, 4 of the
10 v5 patches are proven to send real requests through Concentrate and 2 are proven broken. See REPORT.md.

## Run

```bash
echo 'CONCENTRATE_API_KEY=...' > .env
python3 -m crew run --spec specs/v5 --pin "$(cat .pinned_repos)"   # full pipeline
python3 -m crew sync                                               # Maintainer: real upstream check
python3 -m crew sync --simulate-drift                              # Maintainer: exercise the repair path
python3 -m crew e2e                                                # Tester: install + real request per patch
python3 -m crew rejudge                                            # rebuild full diffs, re-run the Judge
python3 -m crew dashboard                                          # rebuild dashboard.html (+ index.html)
```

Python 3.10+ standard library and `git` only. Schedule `python3 -m crew sync` (cron or a
scheduled task) to keep integrations fresh.

## Layout

- `crew/`: orchestrator, agents, discovery, maintainer, tools, Concentrate client, trace logger, dashboard builder
- `specs/v1` … `specs/v5`: versioned agent prompts plus `config.json`; each iteration is a new folder
- `eval/judge.md`: the fixed evaluation rubric
- `runs/<id>/trace.json` and `runs/<id>/patches/`: full traces and diffs; `runs/maintenance/`: Maintainer checks
- `runs_pilot/`: the first 5-repo pilot runs
- `runs/e2e/`: end-to-end test results; `runs/rejudge/`: the re-grading log
- `dashboard.html` / `index.html`: self-contained visualization of everything above (deployed on Vercel)
