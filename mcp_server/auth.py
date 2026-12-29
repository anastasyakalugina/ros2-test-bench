"""Shared API key for the HTTP transport.

Everyone who may use the bench sees the same data, and nobody needs to know who
asked, so one key checked by the server is enough. Use OAuth instead if users
need their own accounts or different rights.
"""

import hmac
import json


class ApiKeyMiddleware:
    """ASGI middleware: answers 401 unless the request carries the right key.

    The key goes in `Authorization: Bearer <key>` or in `X-API-Key: <key>`.
    """

    def __init__(self, app, api_key):
        self.app = app
        self._key = api_key.encode()

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get('headers') or [])
        given = headers.get(b'x-api-key', b'')
        auth = headers.get(b'authorization', b'')
        if auth.lower().startswith(b'bearer '):
            given = auth[7:].strip()
        if given and hmac.compare_digest(given, self._key):
            await self.app(scope, receive, send)
            return
        body = json.dumps({'error': 'missing or wrong API key'}).encode()
        await send({'type': 'http.response.start', 'status': 401,
                    'headers': [(b'content-type', b'application/json'),
                                (b'www-authenticate', b'Bearer')]})
        await send({'type': 'http.response.body', 'body': body})
