"""Start the MCP server.

    python -m mcp_server          stdio, for Claude Code (see .mcp.json)
    python -m mcp_server --http   Streamable HTTP for a remote deployment

HTTP mode needs BENCH_API_KEY. Settings, all through the environment:
  BENCH_HOST           interface to listen on: 127.0.0.1 locally, 0.0.0.0 on a server
  BENCH_PORT           port, default 8001 (8000 is the sensor's metrics port)
  BENCH_ALLOWED_HOSTS  comma-separated Host values the server answers to, for example
                       bench.example.com; default localhost:*,127.0.0.1:*
"""

import os
import sys

from mcp.server.transport_security import TransportSecuritySettings

from mcp_server.auth import ApiKeyMiddleware
from mcp_server.server import server


def http_app():
    api_key = os.environ.get('BENCH_API_KEY')
    if not api_key:
        sys.exit('BENCH_API_KEY is not set: HTTP mode refuses to start without it.')
    hosts = [h.strip() for h in os.environ.get('BENCH_ALLOWED_HOSTS', 'localhost:*,127.0.0.1:*').split(',') if h.strip()]
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts)
    app = server.streamable_http_app(transport_security=security, host=os.environ.get('BENCH_HOST', '127.0.0.1'))
    return ApiKeyMiddleware(app, api_key)


def main():
    if '--http' in sys.argv[1:]:
        import uvicorn
        uvicorn.run(http_app(), host=os.environ.get('BENCH_HOST', '127.0.0.1'),
                    port=int(os.environ.get('BENCH_PORT', '8001')))
    else:
        server.run('stdio')


if __name__ == '__main__':
    main()
