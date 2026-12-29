#!/usr/bin/env python3
"""PreToolUse hook: stops Claude from pushing to main (or master).

Claude Code sends the planned tool call as JSON on stdin. Exit code 2 blocks the
call, and what we print to stderr goes back to Claude as the reason.
A rule in CLAUDE.md is a request; this hook runs on every Bash call. It only reads
the command text, so a push hidden in a script gets past it: branch protection on
GitHub is the last line of defence.
"""

import json
import os
import re
import shlex
import subprocess
import sys

PROTECTED = {'main', 'master'}
SHELLS = {'sh', 'bash', 'zsh'}
GIT_OPTIONS_WITH_VALUE = {'-C', '-c', '--git-dir', '--work-tree', '--namespace'}
PUSH_OPTIONS_WITH_VALUE = {'-o', '--push-option', '--receive-pack', '--exec'}


def current_branch(cwd):
    try:
        out = subprocess.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=cwd,
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def split_commands(command):
    """Split a shell command line into simple commands, each a list of words."""
    text = command.replace('\\\n', ' ').replace('\n', ' ; ')
    lexer = shlex.shlex(text, posix=True, punctuation_chars=';&|()<>')
    lexer.whitespace_split = True
    lexer.commenters = ''
    try:
        tokens = list(lexer)
    except ValueError:  # unbalanced quotes, for example a heredoc with an apostrophe
        tokens = re.sub(r'([;&|()<>]+)', r' \1 ', text).split()

    commands = [[]]
    skip = False
    for token in tokens:
        if skip:  # the target of a redirect
            skip = False
        elif set(token) <= set(';&|()<>'):
            if set(token) & set('()') or not set(token) & set('<>'):
                commands.append([])
            else:
                if commands[-1] and commands[-1][-1].isdigit():
                    commands[-1].pop()  # the 2 in 2>&1
                skip = True
        else:
            commands[-1].append(token)
    return [words for words in commands if words]


def push_args(words, cwd):
    """(arguments after `git push`, directory it runs in), or None for other commands."""
    names = [os.path.basename(word) for word in words]
    if 'git' not in names:
        return None
    rest = words[names.index('git') + 1:]
    while rest and rest[0].startswith('-'):  # options of git itself, before the subcommand
        if rest[0] == '-C' and len(rest) > 1:
            cwd = os.path.join(cwd, os.path.expanduser(rest[1]))
        rest = rest[2:] if rest[0] in GIT_OPTIONS_WITH_VALUE else rest[1:]
    if not rest or rest[0] != 'push':
        return None
    return rest[1:], cwd


def is_protected(target, cwd):
    dest = target.split(':')[-1].lstrip('+')
    if dest in ('HEAD', '@'):
        dest = current_branch(cwd)
    if not dest and ':' in target or '*' in dest:  # `:` and wildcards include main
        return True
    return dest.removeprefix('refs/').removeprefix('heads/') in PROTECTED


def pushes_to_protected(command, cwd):
    for words in split_commands(command):
        if words[0] == 'cd' and len(words) > 1:
            cwd = os.path.join(cwd, os.path.expanduser(words[1]))
            continue

        if SHELLS & {os.path.basename(word) for word in words}:
            for flag, script in zip(words, words[1:]):
                if re.fullmatch(r'-[a-z]*c', flag) and pushes_to_protected(script, cwd):
                    return True

        push = push_args(words, cwd)
        if push is None:
            continue
        args, where = push
        if {'--all', '--branches', '--mirror'} & set(args):
            return True  # these include main
        refs = []
        skip = False
        for arg in args:
            if skip:
                skip = False
            elif arg in PUSH_OPTIONS_WITH_VALUE:
                skip = True
            elif not arg.startswith('-'):
                refs.append(arg)
        # refs[0] is the remote; without a refspec git pushes the current branch
        if any(is_protected(target, where) for target in refs[1:] or ['HEAD']):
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
