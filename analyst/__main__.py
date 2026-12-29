"""Command line for the test bench analyst.

    python -m analyst ask "Why did the last run fail?" [--deep]
    python -m analyst classify results/history/*.xml [--no-wait]
    python -m analyst classify --batch-id msgbatch_...
    python -m analyst tokens
    python -m analyst eval [--min-accuracy 0.8]

Needs ANTHROPIC_API_KEY. `ask` also needs the bench running (make up, make test).
"""

import argparse
import sys

import anthropic

from analyst import classify, evaluate, triage
from analyst.client import AnalystError, build_client, explain
from analyst.models import model_for

CACHE_MINIMUM_TOKENS = 512   # Sonnet 5.6, Opus 5.6 and Haiku 5.5 cache prompts from 512 tokens


def cmd_ask(client, args):
    result = triage.triage(client, args.question, deep=args.deep,
                           on_text=lambda t: print(t, end='', flush=True))
    u = result.usage
    print(f'\n\n[{result.model}, {result.rounds} round(s); input {u["input_tokens"]}, '
          f'cache read {u["cache_read_input_tokens"]}, cache write {u["cache_creation_input_tokens"]}, '
          f'output {u["output_tokens"]} tokens]', file=sys.stderr)


def cmd_classify(client, args):
    if args.batch_id:
        batch_id = args.batch_id
    else:
        batch = classify.submit(client, args.reports)
        batch_id = batch.id
        print(f'Submitted batch {batch_id} ({batch.request_counts.processing} failures).', file=sys.stderr)
        if args.no_wait:
            print(f'Fetch the labels later: python -m analyst classify --batch-id {batch_id}')
            return
    classify.wait(client, batch_id, on_status=lambda s: print(s, file=sys.stderr))
    labelled, counts = classify.collect(client, batch_id)
    for custom_id, (label, reason) in sorted(labelled.items()):
        print(f'{label:13} {custom_id}  {reason}')
    print('\n' + ', '.join(f'{label}: {n}' for label, n in counts.most_common()))


def cmd_tokens(client, args):
    model = model_for('triage')
    count = client.messages.count_tokens(model=model, system=triage.system_prompt(), tools=triage.TOOLS,
                                         messages=[{'role': 'user', 'content': 'x'}])
    cached = 'yes' if count.input_tokens >= CACHE_MINIMUM_TOKENS else 'no, below the minimum'
    print(f'{model}: the system prompt and tools take {count.input_tokens} tokens; cacheable: {cached}')


def cmd_eval(client, args):
    cases = evaluate.load_golden()
    report = evaluate.run_eval(client, cases, on_case=lambda c, label: print(
        f'{c["id"]} {"ok  " if label == c["label"] else "MISS"} {label}', file=sys.stderr))
    print(report.render())
    if report.accuracy < args.min_accuracy:
        raise AnalystError(f'accuracy {report.accuracy:.0%} is below the required {args.min_accuracy:.0%}')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='analyst', description='Claude API analyst for the ROS 2 test bench')
    sub = parser.add_subparsers(dest='command', required=True)
    ask = sub.add_parser('ask', help='ask about the last run (tool use, streaming, caching)')
    ask.add_argument('question')
    ask.add_argument('--deep', action='store_true', help='use the larger model')
    cls = sub.add_parser('classify', help='label failures in old JUnit reports (Message Batches)')
    cls.add_argument('reports', nargs='*')
    cls.add_argument('--batch-id')
    cls.add_argument('--no-wait', action='store_true')
    sub.add_parser('tokens', help='count the tokens of the cached prompt')
    ev = sub.add_parser('eval', help='score the classifier on the golden set')
    ev.add_argument('--min-accuracy', type=float, default=0.8)
    args = parser.parse_args(argv)
    if args.command == 'classify' and not (args.reports or args.batch_id):
        parser.error('give JUnit reports or --batch-id')

    try:
        client = build_client()
        {'ask': cmd_ask, 'classify': cmd_classify, 'tokens': cmd_tokens, 'eval': cmd_eval}[args.command](client, args)
    except AnalystError as error:
        print(f'error: {error}', file=sys.stderr)
        return 1
    except TypeError as error:  # the SDK looks for credentials only when it sends the first request
        if 'authentication method' not in str(error):
            raise
        print('error: No API credentials: set ANTHROPIC_API_KEY.', file=sys.stderr)
        return 1
    except anthropic.APIError as error:
        print(f'error: {explain(error)}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
