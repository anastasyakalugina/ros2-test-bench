"""One place that builds the API client and turns API errors into advice."""

import anthropic

MAX_RETRIES = 4      # the SDK retries 408, 409, 429, 5xx and 529 with backoff and honours retry-after
TIMEOUT_S = 120.0


class AnalystError(Exception):
    """An error with a message meant for the person at the terminal."""


def build_client(http_client=None, api_key=None):
    try:
        return anthropic.Anthropic(api_key=api_key, max_retries=MAX_RETRIES, timeout=TIMEOUT_S,
                                   http_client=http_client)
    except anthropic.AnthropicError as error:
        raise AnalystError('No API key: set ANTHROPIC_API_KEY.') from error


def explain(error):
    """Turn an SDK exception into one actionable sentence."""
    if isinstance(error, anthropic.AuthenticationError):
        return 'The API key was rejected. Check ANTHROPIC_API_KEY.'
    if isinstance(error, anthropic.RateLimitError):
        wait = error.response.headers.get('retry-after')
        hint = f' Try again in {wait} s.' if wait else ' Try again in a minute.'
        return f'Rate limit reached even after {MAX_RETRIES} retries.{hint}'
    if isinstance(error, anthropic.APIStatusError) and error.status_code == 529:
        return f'The API is overloaded; still failing after {MAX_RETRIES} retries. Try again later.'
    if isinstance(error, anthropic.BadRequestError):
        return f'The request was rejected: {error.message}'
    if isinstance(error, anthropic.APIConnectionError):
        return 'Could not reach the Claude API. Check the network connection.'
    if isinstance(error, anthropic.APIStatusError):
        return f'The API answered {error.status_code}: {error.message}'
    return str(error)
