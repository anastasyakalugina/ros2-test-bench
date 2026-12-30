# Progress

Now: the bench, the MCP server, the analyst and the doctor agent are on `main` (PR #2). Stage 1 (accepted 2026-12-30) connected the stage-pipeline orchestrator.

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
