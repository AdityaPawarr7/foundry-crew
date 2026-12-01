# Foundry Crew

A multi-agent pipeline that takes open-source LLM projects and makes them **Concentrate-compatible**
(adds [Concentrate](https://concentrate.ai), an OpenAI-compatible LLM gateway, as a provider).
It grew out of [foundry](https://github.com/AdityaPawarr7/foundry) and automates its agent playbook.

Built for Project 3b (Multi-agent workflow).

## Agents

| Agent | Kind | Role |
|---|---|---|
| Scout | LLM | Ranks candidate GitHub repos and picks which ones to attempt |
| Recon | LLM | Maps the stack and finds where LLM providers are wired in (playbook Phase 0) |
| Adapter | LLM | Writes the patch as exact find/replace edits (playbook Phase 3) |
| Verifier | Deterministic tools | Applies the edits and checks syntax, base URL, env-var key and no hardcoded secrets |
| Reviewer | LLM | Approves the patch or sends feedback back to the Adapter (loops up to `max_rounds`) |
| Judge | LLM, outside the loop | Independent grader: fixed rubric, different model family (GPT), identical across versions |

Every model call goes through Concentrate itself.

## Run

```bash
echo 'CONCENTRATE_API_KEY=...' > .env
python3 -m crew run --spec specs/v1                     # baseline
python3 -m crew run --spec specs/v2 --pin "$(cat .pinned_repos)"   # same repos, refined specs
python3 -m crew dashboard                               # rebuild dashboard.html
```

No dependencies beyond the Python 3.10+ standard library and `git`.

## Layout

- `crew/`: orchestrator, agents, tools, the Concentrate client, the trace logger and the dashboard builder
- `specs/vN/`: versioned agent prompts plus `config.json` (models, rounds, behavior flags). Each iteration is a new version.
- `eval/judge.md`: the fixed evaluation rubric
- `runs/<id>/trace.json`: the full trace of every run; `runs/<id>/patches/`: the generated diffs
- `dashboard.html`: self-contained visualization of all runs
