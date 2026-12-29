#!/usr/bin/env python3
"""PreToolUse hook: Claude may never push to main (or master).

Claude Code sends the planned tool call as JSON on stdin. Exit code 2 blocks the
call, and what we print to stderr goes back to Claude as the reason.
A rule in CLAUDE.md is a request; this hook is a guarantee.
"""

import json
import re
import shlex
import subprocess
import sys

PROTECTED = {'main', 'master'}


def current_branch(cwd):
    try:
        out = subprocess.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=cwd,
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def pushes_to_protected(command, cwd):
    for part in re.split(r'&&|\|\||;|\n', command):
        try:
            words = shlex.split(part)
        except ValueError:
            words = part.split()
        if 'git' not in words or 'push' not in words:
            continue
        args = words[words.index('push') + 1:]
        refs = [a for a in args if not a.startswith('-')]
        targets = refs[1:]  # refs[0] is the remote
        if not targets:
            if current_branch(cwd) in PROTECTED:
                return True
            continue
        for target in targets:
            dest = target.split(':')[-1].lstrip('+')
            if dest.removeprefix('refs/heads/') in PROTECTED:
                return True
    return False


def main():
    event = json.load(sys.stdin)
    if event.get('tool_name') != 'Bash':
        return 0
    command = event.get('tool_input', {}).get('command', '')
    if pushes_to_protected(command, event.get('cwd') or '.'):
        print('Blocked by .claude/hooks/block_push_to_main.py: this project never pushes to main. '
              'Push a feature branch and open a pull request instead.', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
