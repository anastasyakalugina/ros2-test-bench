# Instructions for Claude

ros2-test-bench: a ROS 2 test bench (fake sensor, pytest suite, Prometheus and Grafana, kind), an MCP server over the results, a Claude API analyst and the bench doctor agent. Owner: Anastasiia. Talk to her in Russian; code, docs and commits in English.

## Before any work

1. Read the first lines and the last section of `docs/PROGRESS.md`, and `docs/PIPELINE.md`.
2. Read the rows of `docs/DECISIONS.md` that touch the task.
3. Python tools need `make mcp-install` once; their tests are `make mcp-test`. The ROS 2 suite runs in Docker (`make test`) and in CI.

## Rules

- One stage, one branch `stage-N-<short>`. Only accepted stages reach `main`, through a pull request.
- After a stage: update `docs/PROGRESS.md` (status, what to check); new decisions go to `docs/DECISIONS.md`.
- Keys (`ANTHROPIC_API_KEY`, `BENCH_API_KEY`) live only in environment variables, never in code or the chat.
- Never invent numbers: accuracy, coverage or results are quoted only from a real run, with its date.
- `make ask`, `make eval` and `make doctor` call the paid API: only when Anastasiia asks.

## Orchestrator

The stage-pipeline orchestrator lives in this repo's `.claude/` (copied from github.com/anastasyakalugina/stage-pipeline, so it works in Claude Code on the web too). Start a task with `/pipeline <task>`: it picks the roles (`.claude/agents/`), `stage-gate` checks each handoff, `release-checklist` closes the stage. Settings are in `.claude/pipeline.json`. On its own the orchestrator reads, writes code and docs on a stage branch, pushes the branch after her yes and opens the pull request. Merging into `main` only on her "merge stage N" with green CI.

The hooks in `.claude/hooks/stage-pipeline/` refuse pushes and commits to `main`, secrets in files, and pushing a stage branch without a progress entry or with code but no new tests; the Stop hook won't finish with red checks. The older `.claude/hooks/block_push_to_main.py` stays as a second guard. If a hook refuses, fix the cause, don't work around it. To update the copy: `node scripts/vendor.mjs <this repo>` from the stage-pipeline repo.
