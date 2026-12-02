"""Synthetic responses only; network and tracing must stay disabled."""
import logging
import socket
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from recon.llm_langchain import LangChainDraftClient
from recon.drafter import DRAFT_MAX_TOKENS, _STOP_REASONS


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("network forbidden")
    monkeypatch.setattr(socket, "socket", blocked)


@pytest.mark.parametrize("content,expected", [
    ("한글\n", "한글\n"),
    ([{"type": "text", "text": "첫"}, {"type": "thinking", "thinking": "hidden"},
      {"type": "text", "text": "둘"}], "첫둘"), ([], ""),
])
@pytest.mark.parametrize("reason", [*_STOP_REASONS, "PRIVATE REASON", None])
def test_contract(content, expected, reason, monkeypatch, caplog):
    from langsmith.run_helpers import get_tracing_context
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-key")
    monkeypatch.setenv("RECON_DRAFT_MODEL", "synthetic-model")
    options = []

    class Chat:
        def invoke(self, messages, **kwargs):
            assert get_tracing_context()["enabled"] is False
            assert [(m.type, m.content) for m in messages] == [("system", "system"), ("human", "user")]
            assert kwargs == {"config": {"callbacks": []}}
            return SimpleNamespace(content=content, response_metadata={"stop_reason": reason})

    def factory(**kwargs):
        assert get_tracing_context()["enabled"] is False
        options.append(kwargs)
        return Chat()

    with caplog.at_level(logging.INFO):
        client = LangChainDraftClient(chat_factory=factory)
        assert client.complete("system", "user") == expected
    assert options == [dict(model="synthetic-model", max_tokens=DRAFT_MAX_TOKENS,
                            max_retries=0, api_key="synthetic-key")]
    assert f"draft_stop_{reason if reason in _STOP_REASONS else 'other'}" in caplog.text
    assert "PRIVATE REASON" not in caplog.text
    assert "synthetic-key" not in caplog.text


def test_exception_propagates_and_context_restored():
    from langsmith import tracing_context
    from langsmith.run_helpers import get_tracing_context
    error = RuntimeError("synthetic private error")

    def factory(**kwargs):
        raise error

    with tracing_context(enabled=True):
        with pytest.raises(RuntimeError) as caught:
            LangChainDraftClient(chat_factory=factory).complete("s", "u")
        assert caught.value is error
        assert get_tracing_context()["enabled"] is True


def test_lazy_import():
    code = '''
import builtins
original = builtins.__import__
def guarded(name, *args, **kwargs):
    if name.startswith(("langchain", "langsmith", "anthropic")):
        raise ImportError("optional dependency absent")
    return original(name, *args, **kwargs)
builtins.__import__ = guarded
import recon.drafter
from recon.llm_langchain import LangChainDraftClient
client = LangChainDraftClient()
try:
    client.complete("s", "u")
except ImportError:
    pass
else:
    raise AssertionError("expected lazy optional import")
'''
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "-c", code], cwd=root,
                            env=os.environ | {"PYTHONPATH": str(root / "src")},
                            capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr


def test_default_factory_is_lazy_and_uses_same_options(monkeypatch):
    import langchain_anthropic
    calls = []
    class Chat:
        def __init__(self, **options):
            calls.append(options)
        def invoke(self, messages, **kwargs):
            return SimpleNamespace(content="fixed", response_metadata={})
    monkeypatch.setattr(langchain_anthropic, "ChatAnthropic", Chat)
    client = LangChainDraftClient(model="synthetic")
    assert calls == []
    assert client.complete("s", "u") == "fixed"
    assert calls[0]["model"] == "synthetic"
    assert "temperature" not in calls[0]
