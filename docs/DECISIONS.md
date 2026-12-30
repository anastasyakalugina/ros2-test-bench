# Decisions

| Date | Decision | Why |
| --- | --- | --- |
| 2026-12-30 | Work goes through the stage-pipeline plugin: one stage, one branch, one pull request; merging only on Anastasiia's "merge stage N" with green CI | the same flow as Iskra Lab, rules enforced by hooks |
| 2026-12-30 | The finishing check runs the Python tool tests only; the ROS 2 suite stays in Docker and CI | it needs Docker and takes minutes; too slow for every stop |
| 2026-12-30 | Paid API runs (`make ask`, `make eval`, `make doctor`) only on Anastasiia's request | they spend money; accuracy is quoted only from a real run |
| 2026-12-30 | The orchestrator is copied into `.claude/` instead of installed as a plugin; `/pipeline` starts a task | the web version of Claude Code didn't install the plugin from project settings |
