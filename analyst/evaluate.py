"""Measure the classifier against a golden set of failures with known labels.

    python -m analyst eval                    # all cases, fails below 80 % accuracy
    python -m analyst eval --min-accuracy 0.9

The golden set (analyst/eval/golden.jsonl) holds failures labelled by hand,
four or five per label, with easy and borderline cases. Change the prompt or
the model, run this, and compare the numbers instead of trusting a feeling.
"""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from analyst.classify import LABELS, classify_one

GOLDEN = Path(__file__).resolve().parent / 'eval' / 'golden.jsonl'


def load_golden(path=GOLDEN):
    cases = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    for case in cases:
        if case['label'] not in LABELS:
            raise ValueError(f"case {case['id']}: unknown label {case['label']!r}")
    return cases


@dataclass
class EvalReport:
    total: int
    correct: int
    per_label: dict          # label -> {'precision', 'recall', 'support'}
    confusion: dict          # (expected, predicted) -> count
    misses: list             # (id, expected, predicted, reason)

    @property
    def accuracy(self):
        return self.correct / self.total if self.total else 0.0

    def render(self):
        lines = [f'Accuracy: {self.correct}/{self.total} = {self.accuracy:.0%}', '',
                 f'{"label":13} {"precision":>9} {"recall":>7} {"cases":>6}']
        for label in LABELS:
            m = self.per_label[label]
            lines.append(f'{label:13} {m["precision"]:>9.0%} {m["recall"]:>7.0%} {m["support"]:>6}')
        lines += ['', 'Confusion (rows: expected, columns: predicted)',
                  ' ' * 14 + ' '.join(f'{lab[:8]:>8}' for lab in LABELS)]
        for expected in LABELS:
            row = ' '.join(f'{self.confusion.get((expected, p), 0):>8}' for p in LABELS)
            lines.append(f'{expected:13} {row}')
        if self.misses:
            lines += ['', 'Misses:'] + [f'  {i}: expected {e}, got {p} ({r})' for i, e, p, r in self.misses]
        return '\n'.join(lines)


def score(cases, predictions):
    """predictions: {case id: (label, reason)}."""
    confusion = Counter()
    misses = []
    for case in cases:
        predicted, reason = predictions[case['id']]
        confusion[(case['label'], predicted)] += 1
        if predicted != case['label']:
            misses.append((case['id'], case['label'], predicted, reason))

    per_label = defaultdict(dict)
    for label in LABELS:
        true_pos = confusion[(label, label)]
        predicted_as = sum(n for (_, p), n in confusion.items() if p == label)
        support = sum(n for (e, _), n in confusion.items() if e == label)
        per_label[label] = {'precision': true_pos / predicted_as if predicted_as else 0.0,
                            'recall': true_pos / support if support else 0.0,
                            'support': support}
    correct = sum(n for (e, p), n in confusion.items() if e == p)
    return EvalReport(len(cases), correct, dict(per_label), dict(confusion), misses)


def run_eval(client, cases, on_case=None):
    predictions = {}
    for case in cases:
        result = classify_one(client, case['test'], case['failure'])
        label, reason = (result.label, result.reason) if result else ('unparsed', 'no complete answer')
        predictions[case['id']] = (label, reason)
        if on_case:
            on_case(case, label)
    return score(cases, predictions)
