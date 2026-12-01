"""E8-05 리플레이 연결: 가짜 수집기와 tmp_path 출력만 쓴다."""
from datetime import date

from test_drafter import FakeClient, kb, no_network
from test_proposals import SyntheticCollector
from eval import baseline
from eval.replay import replay
from recon.drafter import Drafter
from recon.knowledge import KnowledgeBase, KnowledgeError
from recon.output import freshness_path, read_freshness, status_path

import pytest
import yaml


def test_replay_freshness_roundtrip_and_status_bytes_unchanged(tmp_path, kb):
    client = FakeClient()
    rules = {"version": "synthetic", "template": "v1", "items": [], "roles": {}}
    for label, knowledge in (("plain", None), ("draft", kb), ("empty", KnowledgeBase(()))):
        replay(SyntheticCollector(), rules, date(2026, 2, 10), date(2026, 2, 11),
               runner=baseline.run, runner_name="baseline", run_dir=tmp_path / label,
               kb=knowledge, drafter=Drafter(client))
    for day in (date(2026, 2, 10), date(2026, 2, 11)):
        assert status_path(day, tmp_path / "plain").read_bytes() == status_path(day, tmp_path / "draft").read_bytes()
        assert not freshness_path(day, tmp_path / "plain").exists()
        assert not freshness_path(day, tmp_path / "empty").exists()
    first = read_freshness(freshness_path(date(2026, 2, 10), tmp_path / "draft"))
    second = read_freshness(freshness_path(date(2026, 2, 11), tmp_path / "draft"))
    assert second.proposals == first.proposals and len(client.calls) == 1


@pytest.mark.parametrize("mode", ["none", "cached", "anthropic"])
def test_cli_drafter_modes_use_synthetic_paths_only(tmp_path, kb, monkeypatch, mode):
    from eval import replay as module
    root = tmp_path / "root"
    mock = root / "data/mock"
    mock.mkdir(parents=True)
    (mock / "cases.json").write_text("[]", encoding="utf-8")
    rules_path = tmp_path / "rules.yaml"
    rules_path.write_text(yaml.safe_dump({"version": "synthetic", "template": "v1", "items": []}), encoding="utf-8")
    monkeypatch.setattr(module, "ROOT", root)
    monkeypatch.setattr(module, "RULES_PATH", rules_path)
    monkeypatch.setattr(module, "MockCollector", lambda path: SyntheticCollector())
    monkeypatch.setattr(module, "load_knowledge", lambda path: kb)
    client = FakeClient()
    monkeypatch.setattr(module, "AnthropicClient", lambda: client)
    arguments = ["--runner", "baseline", "--from", "2026-02-10", "--to", "2026-02-11",
                 "--out", str(tmp_path / "output"), "--knowledge", str(tmp_path)]
    if mode != "none":
        arguments.extend(["--drafter", mode])
    assert module.main(arguments) == 0
    result = read_freshness(freshness_path(date(2026, 2, 11), tmp_path / "output"))
    assert bool(result.proposals) == (mode == "anthropic")
    assert len(client.calls) == (1 if mode == "anthropic" else 0)
    assert bool(list((mock / "llm_cache").glob("*.json"))) == (mode == "anthropic")


def test_cli_without_knowledge_preserves_status(tmp_path, monkeypatch):
    from eval import replay as module
    mock = tmp_path / "data/mock"
    mock.mkdir(parents=True)
    (mock / "cases.json").write_text("[]", encoding="utf-8")
    rules_path = tmp_path / "rules.yaml"
    rules_path.write_text(yaml.safe_dump({"version": "synthetic", "template": "v1", "items": []}), encoding="utf-8")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "RULES_PATH", rules_path)
    monkeypatch.setattr(module, "MockCollector", lambda path: SyntheticCollector())
    assert module.main(["--runner", "baseline", "--from", "2026-02-10", "--to", "2026-02-10",
                        "--out", str(tmp_path / "output")]) == 0
    assert status_path(date(2026, 2, 10), tmp_path / "output").exists()
    assert not freshness_path(date(2026, 2, 10), tmp_path / "output").exists()


def test_r1_cli_uses_draft_adapter(tmp_path, monkeypatch):
    from eval import replay as module
    from recon.drafter import AnthropicDraftClient
    monkeypatch.setattr(module, "ROOT", tmp_path)
    drafter = module._make_drafter("anthropic")
    assert isinstance(drafter.client.inner, AnthropicDraftClient)


def test_r1_bad_knowledge_preserves_default_status(tmp_path, monkeypatch, caplog):
    from eval import replay as module
    mock = tmp_path / "data/mock"
    mock.mkdir(parents=True)
    (mock / "cases.json").write_text("[]", encoding="utf-8")
    knowledge = tmp_path / "knowledge"
    knowledge.mkdir()
    (knowledge / "broken.md").write_text("PRIVATE BAD KNOWLEDGE", encoding="utf-8")
    rules_path = tmp_path / "rules.yaml"
    rules_path.write_text(yaml.safe_dump({"version": "synthetic", "template": "v1", "items": []}), encoding="utf-8")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "RULES_PATH", rules_path)
    monkeypatch.setattr(module, "MockCollector", lambda path: SyntheticCollector())
    assert module.main(["--runner", "baseline", "--from", "2026-02-10", "--to", "2026-02-11",
                        "--knowledge", str(knowledge), "--out", str(tmp_path / "output")]) == 0
    for day in (date(2026, 2, 10), date(2026, 2, 11)):
        assert status_path(day, tmp_path / "output").exists()
        assert not freshness_path(day, tmp_path / "output").exists()
    assert "freshness_knowledge_failed" in caplog.text
    assert "PRIVATE BAD KNOWLEDGE" not in caplog.text


@pytest.mark.parametrize("exception", [ValueError, KnowledgeError])
def test_r1_freshness_failure_preserves_status_and_previous_result(tmp_path, kb, monkeypatch, caplog, exception):
    from eval import replay as module
    original, previous = module.build_freshness, []
    def sometimes_broken(*args, **kwargs):
        previous.append(kwargs["prev"])
        if args[3].day == 11:
            raise exception("PRIVATE FRESHNESS ERROR")
        return original(*args, **kwargs)
    monkeypatch.setattr(module, "build_freshness", sometimes_broken)
    rules = {"version": "synthetic", "template": "v1", "items": []}
    bundle = replay(SyntheticCollector(), rules, date(2026, 2, 10), date(2026, 2, 12),
                    runner=baseline.run, runner_name="baseline", run_dir=tmp_path,
                    kb=kb, drafter=Drafter(FakeClient()))
    assert len(bundle.days) == 3 and status_path(date(2026, 2, 11), tmp_path).exists()
    assert not freshness_path(date(2026, 2, 11), tmp_path).exists()
    assert previous[1] is previous[2] and previous[1] is not None
    assert read_freshness(freshness_path(date(2026, 2, 12), tmp_path)).proposals == previous[1].proposals
    assert "freshness_build_failed" in caplog.text and "PRIVATE FRESHNESS ERROR" not in caplog.text


@pytest.mark.parametrize("exception", [ValueError, KnowledgeError])
def test_r1_load_boundary_warns_without_exception_payload(tmp_path, monkeypatch, caplog, exception):
    from eval import replay as module
    def broken(path):
        raise exception("PRIVATE LOADER ERROR")
    monkeypatch.setattr(module, "load_knowledge", broken)
    assert module._load_freshness_knowledge(tmp_path) is None
    assert "freshness_knowledge_failed" in caplog.text and exception.__name__ in caplog.text
    assert "PRIVATE LOADER ERROR" not in caplog.text


def test_r1_replay_internal_error_is_not_silenced(tmp_path, kb, monkeypatch):
    from eval import replay as module
    def broken(*args, **kwargs):
        raise RuntimeError("synthetic internal bug")
    monkeypatch.setattr(module, "build_freshness", broken)
    rules = {"version": "synthetic", "template": "v1", "items": []}
    with pytest.raises(RuntimeError, match="synthetic internal bug"):
        replay(SyntheticCollector(), rules, date(2026, 2, 10), date(2026, 2, 10),
               runner=baseline.run, runner_name="baseline", run_dir=tmp_path, kb=kb)
