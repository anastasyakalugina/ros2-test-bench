"""Which model does which job, and why.

- classify: Haiku 5.5. One short label per failure, many failures at a time:
  the cheapest and fastest model is enough, and it runs in a batch.
- triage: Sonnet 5.6. Several tool calls and a short report while you wait:
  fast, and strong enough to reason over the measurements.
- deep: Opus 5.6. Only when you ask for it (--deep), for a run that the
  quick triage could not explain.

Override any of them with ANALYST_MODEL_CLASSIFY, ANALYST_MODEL_TRIAGE or
ANALYST_MODEL_DEEP, for example when a newer model comes out.
"""

import os

DEFAULTS = {
    'classify': 'claude-haiku-5-5',
    'triage': 'claude-sonnet-5-6',
    'deep': 'claude-opus-5-6',
}


def model_for(job):
    if job not in DEFAULTS:
        raise ValueError(f'unknown job {job!r}; expected one of {sorted(DEFAULTS)}')
    return os.environ.get(f'ANALYST_MODEL_{job.upper()}', DEFAULTS[job])
