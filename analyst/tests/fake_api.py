"""A fake Claude API for tests: queued responses, every request recorded."""

import json

import httpx2

from analyst.client import build_client


def sse(*events):
    """Server-sent events body from (event_name, data) pairs."""
    return ''.join(f'event: {name}\ndata: {json.dumps(data)}\n\n' for name, data in events)


def stream_body(blocks, stop_reason, usage=None, model='claude-sonnet-5-6'):
    """A streamed message. blocks: ('text', str) or ('tool_use', id, name, input_dict)."""
    usage = usage or {'input_tokens': 30, 'output_tokens': 1,
                      'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}
    events = [('message_start', {'type': 'message_start', 'message': {
        'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': model, 'content': [],
        'stop_reason': None, 'stop_sequence': None, 'usage': usage}})]
    for i, block in enumerate(blocks):
        if block[0] == 'text':
            events += [('content_block_start', {'type': 'content_block_start', 'index': i,
                                                'content_block': {'type': 'text', 'text': ''}}),
                       ('content_block_delta', {'type': 'content_block_delta', 'index': i,
                                                'delta': {'type': 'text_delta', 'text': block[1]}})]
        else:
            _, tool_id, name, tool_input = block
            events += [('content_block_start', {'type': 'content_block_start', 'index': i,
                                                'content_block': {'type': 'tool_use', 'id': tool_id,
                                                                  'name': name, 'input': {}}}),
                       ('content_block_delta', {'type': 'content_block_delta', 'index': i,
                                                'delta': {'type': 'input_json_delta',
                                                          'partial_json': json.dumps(tool_input)}})]
        events.append(('content_block_stop', {'type': 'content_block_stop', 'index': i}))
    events += [('message_delta', {'type': 'message_delta',
                                  'delta': {'stop_reason': stop_reason, 'stop_sequence': None},
                                  'usage': {'output_tokens': 40}}),
               ('message_stop', {'type': 'message_stop'})]
    return sse(*events)


def message(text, model='claude-haiku-5-5'):
    return {'id': 'msg_x', 'type': 'message', 'role': 'assistant', 'model': model,
            'content': [{'type': 'text', 'text': text}], 'stop_reason': 'end_turn',
            'stop_sequence': None, 'usage': {'input_tokens': 50, 'output_tokens': 20}}


def batch(batch_id='msgbatch_1', status='in_progress', processing=2, succeeded=0):
    return {'id': batch_id, 'type': 'message_batch', 'processing_status': status,
            'request_counts': {'processing': processing, 'succeeded': succeeded, 'errored': 0,
                               'canceled': 0, 'expired': 0},
            'created_at': '2026-12-29T10:00:00Z', 'expires_at': '2026-12-30T10:00:00Z',
            'ended_at': '2026-12-29T10:05:00Z' if status == 'ended' else None,
            'cancel_initiated_at': None, 'archived_at': None,
            'results_url': f'https://api.anthropic.com/v1/messages/batches/{batch_id}/results'
            if status == 'ended' else None}


class FakeAPI:
    """routes: {(method, path): [response, response, ...]}, used in order; the last one repeats."""

    def __init__(self, routes):
        self.routes = {key: list(value) for key, value in routes.items()}
        self.requests = []

    def handler(self, request):
        key = (request.method, request.url.path)
        body = json.loads(request.content) if request.content else None
        self.requests.append((key, body))
        queue = self.routes.get(key)
        if not queue:
            return httpx2.Response(404, json={'type': 'error', 'error': {'type': 'not_found_error',
                                                                         'message': f'no fake for {key}'}})
        response = queue.pop(0) if len(queue) > 1 else queue[0]
        return response() if callable(response) else response

    def client(self):
        return build_client(http_client=httpx2.Client(transport=httpx2.MockTransport(self.handler)),
                            api_key='test-key')

    def bodies(self, method, path):
        return [body for key, body in self.requests if key == (method, path)]


def ok_stream(body):
    return httpx2.Response(200, text=body, headers={'content-type': 'text/event-stream'})


def ok_json(data):
    return httpx2.Response(200, json=data)


def error(status, kind, msg, headers=None):
    return httpx2.Response(status, json={'type': 'error', 'error': {'type': kind, 'message': msg}},
                           headers=headers or {})
