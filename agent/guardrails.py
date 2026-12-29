"""Deterministic guardrails for the bench doctor agent.

The model decides what to investigate; these rules decide what it may touch,
and they are code, so no prompt can talk the agent past them:

- no shell at all (Bash is blocked even if someone adds it to allowed_tools);
- files may be written only inside reports/, never anywhere else in the repo;
- the agent may not finish before it has written its report.
"""

from pathlib import Path

REPORTS_DIR = 'reports'
WRITE_TOOLS = {'Write', 'Edit', 'MultiEdit', 'NotebookEdit'}
SHELL_TOOLS = {'Bash', 'BashOutput', 'KillShell'}


def write_allowed(path, cwd):
    """True if `path` resolves to a file inside <cwd>/reports/."""
    if not path:
        return False
    root = (Path(cwd) / REPORTS_DIR).resolve()
    target = (Path(cwd) / path).resolve()
    return target != root and root in target.parents


def check_tool(tool_name, tool_input, cwd):
    """Return None if the call may go ahead, or the reason to refuse it."""
    if tool_name in SHELL_TOOLS:
        return 'The bench doctor has no shell. Use the bench tools and Read/Grep/Glob instead.'
    if tool_name in WRITE_TOOLS:
        path = tool_input.get('file_path') or tool_input.get('notebook_path') or ''
        if not write_allowed(path, cwd):
            return f'Writing is allowed only inside {REPORTS_DIR}/; refused: {path or "(no path)"}'
    return None


def deny(reason):
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                   'permissionDecision': 'deny',
                                   'permissionDecisionReason': reason}}


async def pre_tool_use(hook_input, tool_use_id, context):
    """PreToolUse hook for the Agent SDK."""
    reason = check_tool(hook_input.get('tool_name', ''), hook_input.get('tool_input') or {},
                        hook_input.get('cwd') or '.')
    return deny(reason) if reason else {}


def reports_written_since(cwd, since):
    folder = Path(cwd) / REPORTS_DIR
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob('*.md') if p.stat().st_mtime >= since)


def stop_requires_report(started_at):
    """Stop hook factory: block finishing until a report exists, but only once, to avoid a loop."""
    async def stop(hook_input, tool_use_id, context):
        if hook_input.get('stop_hook_active'):
            return {}
        if reports_written_since(hook_input.get('cwd') or '.', started_at):
            return {}
        return {'decision': 'block',
                'reason': f'Write the triage report to {REPORTS_DIR}/<date>-triage.md before finishing.'}
    return stop
