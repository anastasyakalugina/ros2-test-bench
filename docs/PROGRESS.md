# Progress

Now: the bench, the MCP server, the analyst and the doctor agent are on `main` (PR #2). Stage 1 (accepted 2026-12-30) connected the stage-pipeline orchestrator; stage 2 puts it into the repo so `/pipeline` works on the web.

## Stage 1 — connect the stage-pipeline orchestrator · accepted 2026-12-30

- [x] `.claude/pipeline.json`: protected `main`, the Python tool tests as the finishing check, code and test paths for this repo
- [x] the plugin is enabled for the project in `.claude/settings.json`, next to the existing push hook
- [x] `CLAUDE.md`, `docs/PIPELINE.md` and `docs/DECISIONS.md` started
- [ ] Anastasiia: open the repo in Claude Code, trust the folder, accept the plugin, run `/stage-pipeline:pipeline what's next?`

No new tests: configuration and docs only; the plugin's own hooks are tested in the stage-pipeline repo.

What to check:
1. `claude plugin list` in the repo shows `stage-pipeline@anastasiia-kit` enabled.
2. Asking Claude to `git push origin main` is refused with a reason.
3. `/stage-pipeline:pipeline` answers which phase the project is in and proposes the next stage.

## Stage 2 — the orchestrator inside the repo, `/pipeline` on the web · accepted 2026-12-30

- [x] skills `pipeline`, `stage-gate`, `handoff`, `release-checklist`, the six roles and the hooks copied into `.claude/` from stage-pipeline 0.1.0: Claude Code on the web didn't install the plugin, so the command wasn't found
- [x] hooks wired in `.claude/settings.json`; the plugin entries removed so hooks don't run twice
- [x] the hooks' own tests (24) run in this repo: `node --test .claude/hooks/stage-pipeline/*.test.mjs`, added to the finishing checks
- [x] `CLAUDE.md`: start a task with `/pipeline <task>`

What to check:
1. A new Claude Code session on ros2-test-bench: `/pipeline what's next?` answers with the current phase and a proposed stage 3.
2. Asking it to `git push origin main` is refused with a reason.
