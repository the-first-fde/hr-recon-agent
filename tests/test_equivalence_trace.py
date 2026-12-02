"""Synthetic script-level observation comparison."""
import json
import logging
import os
import socket

import pytest

from eval import equivalence_trace as trace
from eval import equivalence as eq
from recon import notion_normalize


@pytest.fixture
def checkout_out(tmp_path, monkeypatch):
    checkout = tmp_path / 'checkout'
    checkout.mkdir()
    out = checkout / 'out'
    monkeypatch.setattr(eq, 'ROOT', checkout)
    monkeypatch.setattr(notion_normalize, 'OUT_ROOT', out)
    return out


@pytest.mark.parametrize('fallback_logging', [False, True])
def test_four_modes_success_and_failure(checkout_out, monkeypatch, fallback_logging):
    if fallback_logging:
        monkeypatch.setattr(logging.getLogger('recon.proposals'), 'propagate', False)
    def blocked(*args, **kwargs):
        raise AssertionError('external network forbidden')
    monkeypatch.setattr(socket.socket, 'connect', blocked)
    monkeypatch.setenv('LANGSMITH_TRACING', 'true')
    monkeypatch.setenv('LANGCHAIN_TRACING_V2', 'true')
    environment = dict(os.environ)
    report = trace.compare_trace(checkout_out / 'comparison', loopback=False)
    assert dict(os.environ) == environment
    assert report['status'] == 'equal'
    assert report['network_calls'] == 0
    assert {c['case'] for c in report['cases']} == {'success', 'draft_incomplete'}
    for case in report['cases']:
        assert len(case['modes']) == 4
        assert all(mode['equal'] for mode in case['modes'])
        assert case['modes'][0]['exit_code'] == (0 if case['case'] == 'success' else 1)
    assert report['payloads'] == 4
    for case in report['cases']:
        on = next(mode for mode in case['modes'] if mode['mode'] == 'on')
        assert {run['step'] for run in on['trace_outputs']} == {'run', 'freshness'}
        for run in on['trace_outputs']:
            assert run['calls'] == (1 if case['case'] == 'success' else 0)
            if case['case'] == 'draft_incomplete':
                assert run['error_code'] == 'draft_incomplete'
    assert report['inputs']
    assert 'Synthetic policy' not in json.dumps(report)
    for path in checkout_out.rglob('*'):
        assert not path.is_symlink()
        if path.is_file():
            data = path.read_bytes()
            data.decode('utf-8')
            assert b'\r' not in data


def test_trace_cli_dispatch(checkout_out, monkeypatch, capsys):
    monkeypatch.setattr(trace, 'loopback_check', lambda: {'status': 'send_failed'})
    assert eq.main(['--step', 'trace', '--out', str(checkout_out / 'report')]) == 0
    assert capsys.readouterr().out == 'equivalence: equal\n'


def test_checkout_fixture_preserves_input_boundary(checkout_out, tmp_path):
    inside = eq.output_path(checkout_out / 'comparison' / 'inputs')
    inside.mkdir(parents=True)
    assert eq.input_path(inside) == inside
    outside = tmp_path / 'outside-checkout'
    outside.mkdir()
    with pytest.raises(ValueError, match='^invalid_path$'):
        eq.input_path(outside)
