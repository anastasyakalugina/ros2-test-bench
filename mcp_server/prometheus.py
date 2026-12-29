"""A small read-only client for the Prometheus HTTP API."""

import os

import httpx

DEFAULT_URL = 'http://localhost:9090'


class PrometheusUnavailable(Exception):
    """Prometheus could not be reached or answered with an error."""


class Prometheus:

    def __init__(self, base_url=None, transport=None, timeout=5.0):
        self.base_url = (base_url or os.environ.get('PROMETHEUS_URL') or DEFAULT_URL).rstrip('/')
        self._transport = transport
        self._timeout = timeout

    async def query(self, promql):
        """Run an instant query; return a list of (labels, value) pairs."""
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=self._timeout) as client:
                response = await client.get(f'{self.base_url}/api/v1/query', params={'query': promql})
        except httpx.HTTPError as error:
            raise PrometheusUnavailable(
                f'Prometheus is not reachable at {self.base_url} ({error.__class__.__name__}). '
                'Start the stack with `make up`, or set PROMETHEUS_URL.') from error

        try:
            body = response.json()
        except ValueError as error:
            raise PrometheusUnavailable(
                f'Prometheus at {self.base_url} answered HTTP {response.status_code} without JSON.') from error

        if body.get('status') != 'success':
            raise PrometheusUnavailable(
                f'Prometheus rejected the query {promql!r}: {body.get("error", "unknown error")}')

        data = body['data']
        if data['resultType'] == 'scalar':
            return [({}, float(data['result'][1]))]
        return [(item['metric'], float(item['value'][1])) for item in data['result']]
