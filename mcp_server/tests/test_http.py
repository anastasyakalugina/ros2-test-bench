"""The HTTP transport: API key and allowed hosts, against a real uvicorn server."""

import socket
import threading
import time

import httpx
import pytest
import uvicorn

from mcp_server.__main__ import http_app

KEY = 'test-key-123'
INIT = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
        'params': {'protocolVersion': '2025-06-18', 'capabilities': {},
                   'clientInfo': {'name': 'pytest', 'version': '0'}}}
HEADERS = {'Accept': 'application/json, text/event-stream', 'Content-Type': 'application/json'}


@pytest.fixture(scope='module')
def base_url():
    mp = pytest.MonkeyPatch()
    mp.setenv('BENCH_API_KEY', KEY)
    mp.setenv('BENCH_ALLOWED_HOSTS', 'bench.example.com,127.0.0.1:*')
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    config = uvicorn.Config(http_app(), host='127.0.0.1', port=port, log_level='warning')
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield f'http://127.0.0.1:{port}/mcp'
    srv.should_exit = True
    thread.join(timeout=5)
    mp.undo()


def test_without_a_key_the_answer_is_401(base_url):
    response = httpx.post(base_url, json=INIT, headers=HEADERS)
    assert response.status_code == 401


def test_a_wrong_key_is_401(base_url):
    response = httpx.post(base_url, json=INIT, headers={**HEADERS, 'Authorization': 'Bearer nope'})
    assert response.status_code == 401


def test_the_right_key_gets_through(base_url):
    response = httpx.post(base_url, json=INIT, headers={**HEADERS, 'Authorization': f'Bearer {KEY}'})
    assert response.status_code == 200
    assert 'ros2-test-bench' in response.text


def test_the_x_api_key_header_works_too(base_url):
    response = httpx.post(base_url, json=INIT, headers={**HEADERS, 'X-API-Key': KEY})
    assert response.status_code == 200


def test_a_host_that_is_not_allowed_is_refused(base_url):
    response = httpx.post(base_url, json=INIT,
                          headers={**HEADERS, 'Authorization': f'Bearer {KEY}', 'Host': 'evil.example.com'})
    assert response.status_code in (400, 403, 421)


def test_http_mode_refuses_to_start_without_a_key(monkeypatch):
    monkeypatch.delenv('BENCH_API_KEY', raising=False)
    with pytest.raises(SystemExit):
        http_app()
