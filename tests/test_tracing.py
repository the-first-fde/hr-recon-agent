"""Metadata-only tracing; no external transport."""
import json
import os

import pytest

from recon.tracing import CountingClient, LangSmithTracer, NullTracer, make_tracer


from eval.equivalence_trace import Receiver

def test_opt_in_and_missing_key_never_construct(monkeypatch):
    def forbidden(**kwargs):
        pytest.fail('must not construct client')
    monkeypatch.setenv('LANGSMITH_API_KEY', 'synthetic-key')
    assert isinstance(make_tracer('none', client_factory=forbidden), NullTracer)
    monkeypatch.delenv('LANGSMITH_API_KEY')
    assert isinstance(make_tracer('langsmith', client_factory=forbidden), NullTracer)


def test_tree_filters_steps_errors_and_metadata(monkeypatch, caplog):
    monkeypatch.setenv('LANGSMITH_API_KEY', 'synthetic-key')
    monkeypatch.setenv('LANGSMITH_TRACING', 'true')
    before = dict(os.environ)
    client = Receiver()
    tracer = make_tracer('langsmith', client_factory=lambda **kw: client)
    with tracer.span('freshness'):
        tracer.count_call()
        with tracer.span('freshness'):
            tracer.fail('draft_incomplete')
        with tracer.span('PRIVATE PROMPT'):
            tracer.fail('PRIVATE ERROR')
    tracer.close()
    tracer.close()
    assert os.environ == before
    assert client.closed
    assert len(client.runs) == 3
    root = next(r for r in client.runs if r['name'] == 'run')
    assert root['outputs']['calls'] == 1
    assert root['outputs']['error_code'] == 'draft_incomplete'
    for run in client.runs:
        assert set(run) == {'id', 'name', 'run_type', 'inputs', 'outputs', 'parent_run_id', 'trace_id', 'project_name', 'start_time', 'end_time', 'dotted_order', 'error'}
        assert run['inputs'] == {}
        assert set(run['outputs']) <= {'elapsed_ms', 'calls', 'error_code'}
        assert run['trace_id'] == root['id']
    payload = json.dumps(client.runs, default=str) + caplog.text
    for secret in ('PRIVATE PROMPT', 'PRIVATE ERROR', 'synthetic-key'):
        assert secret not in payload


@pytest.mark.parametrize('where', ['construct', 'send', 'close'])
def test_tracing_errors_never_replace_business_exception(monkeypatch, caplog, where):
    monkeypatch.setenv('LANGSMITH_API_KEY', 'synthetic-key')
    class Broken(Receiver):
        def create_run(self, **payload):
            if where == 'send':
                raise RuntimeError('SECRET EXCEPTION')
        def close(self):
            if where == 'close':
                raise RuntimeError('SECRET EXCEPTION')
    def factory(**kw):
        if where == 'construct':
            raise RuntimeError('SECRET EXCEPTION')
        return Broken()
    caplog.set_level('DEBUG', logger='recon.tracing')
    tracer = make_tracer('langsmith', client_factory=factory)
    error = ValueError('BUSINESS ERROR')
    with pytest.raises(ValueError) as caught:
        with tracer.span('freshness'):
            raise error
    tracer.close()
    assert caught.value is error
    assert 'trace_send_failed RuntimeError' in caplog.text
    assert 'SECRET EXCEPTION' not in caplog.text


def test_counting_client_counts_failed_attempts_without_retaining_content():
    class Inner:
        model = 'synthetic'
        def complete(self, system, user):
            raise ValueError('PRIVATE')
    tracer = LangSmithTracer(Receiver)
    client = CountingClient(Inner(), tracer)
    with pytest.raises(ValueError):
        client.complete('PROMPT', 'BODY')
    assert client.model == 'synthetic'
    assert tracer.calls == 1
    assert set(vars(client)) == {'inner', 'tracer'}


def test_constructor_options_disable_sdk_enrichment(monkeypatch):
    monkeypatch.setenv('LANGSMITH_API_KEY', 'synthetic-key')
    options = []
    def factory(**kwargs):
        options.append(kwargs)
        return Receiver()
    make_tracer('langsmith', client_factory=factory).close()
    assert options == [dict(api_key='synthetic-key',
        api_urls={'https://api.smith.langchain.com': 'synthetic-key'},
        auto_batch_tracing=False, timeout_ms=1000, hide_inputs=True, hide_outputs=False,
        hide_metadata=True, omit_traced_runtime_info=True, tracing_mode='langsmith',
        tracing_sampling_rate=1.0, workspace_id='')]


def test_no_optional_dependency_is_safe(monkeypatch):
    import builtins
    original = builtins.__import__
    def blocked(name, *args, **kwargs):
        if name == 'langsmith' or name.startswith('langsmith.'):
            raise ModuleNotFoundError('synthetic unavailable')
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', blocked)
    monkeypatch.setenv('LANGSMITH_API_KEY', 'synthetic-key')
    assert isinstance(make_tracer('langsmith'), NullTracer)


def test_finalized_utc_times_and_dotted_order():
    from datetime import datetime, timezone
    from recon import tracing
    client = Receiver()
    before = datetime.now(timezone.utc)
    tracer = make_tracer('langsmith', client_factory=lambda **kw: client,
                         environ={'LANGSMITH_API_KEY': 'synthetic-key'})
    with tracer.span('freshness'):
        tracer.fail('draft_incomplete')
    tracer.close()
    after = datetime.now(timezone.utc)
    root, child = client.runs
    assert tracing.STEPS == {'run', 'freshness'}
    for run in client.runs:
        assert before <= run['start_time'] <= run['end_time'] <= after
        assert run['start_time'].utcoffset().total_seconds() == 0
        suffix = run['start_time'].strftime('%Y%m%dT%H%M%S%fZ') + run['id']
        assert run['dotted_order'].endswith(suffix)
        assert run['error'] == run['outputs']['error_code'] == 'draft_incomplete'
    assert child['dotted_order'].startswith(root['dotted_order'] + '.')
    assert root['start_time'] <= child['start_time'] <= child['end_time'] <= root['end_time']


def test_make_tracer_catches_environment_errors():
    class BrokenEnvironment:
        def get(self, *args):
            raise RuntimeError('PRIVATE CONFIGURATION')
    assert isinstance(make_tracer('langsmith', environ=BrokenEnvironment()), NullTracer)


def test_error_codes_stay_in_sync():
    import ast
    import inspect
    from recon import notion_live, tracing
    tree = ast.parse(inspect.getsource(notion_live))
    codes = {node.args[0].value for node in ast.walk(tree)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
             and node.func.id == 'LiveRunError' and node.args
             and isinstance(node.args[0], ast.Constant)}
    assert tracing.ERRORS == codes


@pytest.mark.parametrize('boundary', ['collector', 'run_live'])
def test_script_general_failure_records_engine_failed_and_closes(monkeypatch, tmp_path, boundary):
    from scripts import run_notion_freshness as script
    client = Receiver()
    tracer = LangSmithTracer(lambda: client)
    monkeypatch.setattr(script, 'make_tracer', lambda *args, **kwargs: tracer)
    def broken(*args, **kwargs):
        raise RuntimeError('PRIVATE FAILURE')
    if boundary == 'collector':
        monkeypatch.setattr(script, 'MockCollector', broken)
    else:
        monkeypatch.setattr(script, 'MockCollector', lambda *args: object())
        monkeypatch.setattr(script, 'run_live', broken)
    assert script.main(['--mock', str(tmp_path), '--drafter', 'none']) == 1
    assert client.closed
    assert all(run['error'] == 'engine_failed' for run in client.runs)


@pytest.mark.parametrize('status', [200, 500])
def test_actual_client_wire_payload_and_headers(monkeypatch, tmp_path, status):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    import socket
    from recon.tracing import _client_factory
    pytest.importorskip('langsmith')
    received = []
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers['Content-Length']))
            received.append((self.path, dict(self.headers), json.loads(body.decode('utf-8'))))
            self.send_response(status)
            self.end_headers()
            self.wfile.write(b'{}')
        def log_message(self, *args):
            pass
    monkeypatch.setenv('LANGSMITH_WORKSPACE_ID', 'synthetic-workspace')
    monkeypatch.setenv('LANGSMITH_ENDPOINT', 'http://127.0.0.1:1')
    monkeypatch.setenv('LANGSMITH_PROJECT', 'PRIVATE PROJECT')
    monkeypatch.setenv('LANGSMITH_TRACING', 'true')
    monkeypatch.setenv('LANGSMITH_FAILED_TRACES_DIR', str(tmp_path / 'failed'))
    # HTTPServer resolves its own name by default; keep this test DNS-free.
    monkeypatch.setattr(socket, 'getfqdn', lambda name: name)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f'http://127.0.0.1:{server.server_port}'
        def factory(**options):
            import requests
            session = requests.Session()
            session.trust_env = False
            options['session'] = session
            options['api_urls'] = {url: 'synthetic-key'}
            return _client_factory(**options)
        tracer = make_tracer('langsmith', client_factory=factory,
                             environ={'LANGSMITH_API_KEY': 'synthetic-key'})
        with tracer.span('freshness'):
            tracer.fail('draft_incomplete')
        tracer.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert len(received) == (2 if status == 200 else 1)
    assert tracer.send_failed is (status != 200)
    for path, headers, payload in received:
        assert path == '/runs'
        assert {k.lower() for k in headers} == {
            'host', 'user-agent', 'accept-encoding', 'accept', 'connection',
            'x-api-key', 'content-length', 'content-type'}
        assert headers['x-api-key'] == 'synthetic-key'
        assert set(payload) == {'id', 'name', 'run_type', 'inputs', 'outputs',
            'parent_run_id', 'trace_id', 'session_name', 'start_time', 'end_time',
            'dotted_order', 'error'}
        assert payload['session_name'] == 'e825'
        assert payload['inputs'] == {}
        assert payload['error'] == 'draft_incomplete'
        assert set(payload['outputs']) == {'elapsed_ms', 'calls', 'error_code'}
        assert 'synthetic-workspace' not in json.dumps(payload)
    assert not (tmp_path / 'failed').exists()
