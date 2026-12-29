"""The PreToolUse hook that keeps Claude from pushing to main."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[2] / '.claude' / 'hooks' / 'block_push_to_main.py'


def run_hook(command, cwd, tool='Bash'):
    event = {'tool_name': tool, 'tool_input': {'command': command}, 'cwd': str(cwd)}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event),
                          capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(['git', *args], cwd=tmp_path, check=True, capture_output=True)
    git('init', '-b', 'main')
    git('-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '--allow-empty', '-m', 'init')
    return tmp_path, git


@pytest.mark.parametrize('command', [
    'git push origin main',
    'git push -u origin main',
    'git push --force origin HEAD:main',
    'git push origin +feature:main',
    'git push origin refs/heads/master',
    'make test && git push origin main',
    'git push origin HEAD',
    'git push origin @',
    'git push origin 2>&1',
    'git push origin main 2>&1 | tail -3',
    'git push --all origin',
    'git push origin "refs/heads/*"',
    'git push origin :',
    'git push -o ci.skip origin main',
    '(git push origin main)',
    'git push origin main&',
    '/usr/bin/git push origin main',
    'git -c push.default=current push',
    "bash -c 'git push origin main'",
    "bash -lc 'git push origin main'",
    'git status\ngit push origin main',
    'git push \\\n  origin main',
    "echo it's done; git push origin main",
])
def test_pushes_to_main_are_blocked(repo, command):
    path, _ = repo
    result = run_hook(command, path)
    assert result.returncode == 2
    assert 'never pushes to main' in result.stderr


def test_a_bare_push_from_main_is_blocked(repo):
    path, _ = repo
    assert run_hook('git push', path).returncode == 2


@pytest.mark.parametrize('command', [
    'git push origin feature/mcp-server',
    'git push -u origin mcp-server',
    'git status',
    'echo "do not git push origin main"',
    'git push origin HEAD',
    'git push origin main:feature',
    'git push -o ci.skip origin feature 2>&1 | tail -3',
    "bash -c 'git push origin feature'",
    'git commit -m push',
    'git commit -m "docs; git push origin main"',
])
def test_other_commands_pass(repo, command):
    path, git = repo
    git('checkout', '-b', 'feature')
    assert run_hook(command, path).returncode == 0


def test_a_bare_push_from_a_feature_branch_passes(repo):
    path, git = repo
    git('checkout', '-b', 'feature')
    assert run_hook('git push', path).returncode == 0


def test_the_directory_the_push_runs_in_counts(repo, tmp_path_factory):
    path, _ = repo
    elsewhere = tmp_path_factory.mktemp('elsewhere')
    assert run_hook(f'git -C {path} push', elsewhere).returncode == 2
    assert run_hook(f'cd {path} && git push', elsewhere).returncode == 2


def test_other_tools_are_ignored(repo):
    path, _ = repo
    assert run_hook('git push origin main', path, tool='Read').returncode == 0
