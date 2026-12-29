"""Run the bench doctor.

    python -m agent                       # investigate the last run
    python -m agent "Is the node healthy right now?"
    python -m agent --allow-run           # may run the suite first
    python -m agent --deep                # larger model

Needs the Claude Code CLI (the Agent SDK runs it) and ANTHROPIC_API_KEY or a
Claude login, plus the bench running (make up). Exit code 0 means the run is
green, 2 that it needs attention, 1 that the agent itself failed.
"""

import argparse
import asyncio
import json
import sys

from agent.doctor import investigate

DEFAULT_QUESTION = 'Investigate the last test run and tell me whether it can be trusted.'


def main(argv=None):
    parser = argparse.ArgumentParser(prog='agent', description='Bench doctor (Claude Agent SDK)')
    parser.add_argument('question', nargs='?', default=DEFAULT_QUESTION)
    parser.add_argument('--allow-run', action='store_true', help='let the agent run the test suite')
    parser.add_argument('--deep', action='store_true', help='use the larger model')
    args = parser.parse_args(argv)

    try:
        result = asyncio.run(investigate(args.question, allow_run=args.allow_run, deep=args.deep,
                                         on_text=lambda t: print(t, flush=True)))
    except Exception as error:  # CLI not installed, not logged in, MCP server failed to start
        print(f'error: {error.__class__.__name__}: {error}', file=sys.stderr)
        return 1

    cost = f'${result.cost_usd:.3f}' if result.cost_usd is not None else 'unknown'
    print(f'\n[{result.turns} turns, cost {cost}, {len(result.denials)} refused tool calls]', file=sys.stderr)
    if result.is_error or not result.verdict:
        print('error: the agent did not return a verdict', file=sys.stderr)
        return 1
    print(json.dumps(result.verdict, indent=2))
    return 0 if result.verdict['verdict'] == 'green' else 2


if __name__ == '__main__':
    sys.exit(main())
