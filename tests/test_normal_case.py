"""E1-06: 정상 온보딩 비교 케이스(합성 가명 하윤슬)와 리플레이 --mock. 데이터팩 없이 돈다."""
import importlib.util
import json
from datetime import datetime

import pytest
import yaml

from eval.replay import ROOT, _arguments, main
from recon import pipeline
from recon.collectors import MockCollector

CUTOFF_DAYS = ("2026-10-05", "2026-10-23", "2026-11-23")


@pytest.fixture(scope="module")
def builder():
    spec = importlib.util.spec_from_file_location("build_normal_case", ROOT / "scripts" / "build_normal_case.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def mock_dir(builder, tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "OUT", tmp_path / "mock_normal")
    monkeypatch.setattr(builder, "ROOT", tmp_path)
    assert builder.main() == 0
    return tmp_path / "mock_normal"


def test_generated_events_are_synthetic_and_verified(builder):
    events, checks, labels, problems = builder.build()
    assert problems == []
    assert events and checks and len(labels) == len(events)
    assert all(e["case_hint"] is None and e["source"] == builder.SOURCE for e in events)
    assert not any(e["channel"] == "chat" and e["kind"] == "dm" for e in events)
    assert max(datetime.fromisoformat(e["ts"]) for e in events) <= builder.CUTOFF
    assert len({e["ref"] for e in events}) == len(events)


@pytest.mark.parametrize("day", CUTOFF_DAYS)
def test_normal_case_has_no_late_delay_or_mismatch(mock_dir, day):
    rules = yaml.safe_load((ROOT / "rules" / "evidence_rules.yaml").read_text(encoding="utf-8"))
    as_of = datetime.fromisoformat(f"{day}T18:00:00+09:00")
    case, = pipeline.run(MockCollector(mock_dir), rules, as_of).cases
    assert case.name == "하윤슬"
    summary = case.summary.model_dump()
    status, mismatch = summary["status"], summary["mismatch"]
    assert status["늦게 완료"] == status["지연"] == status["진행 중"] == 0
    assert all(count == 0 for count in mismatch.values())
    assert json.loads((mock_dir / "distractors.jsonl").read_text(encoding="utf-8") or "null") is None


def test_replay_mock_default_and_guards(tmp_path, capsys):
    assert _arguments([]).mock is None          # 기본 data/mock 은 실행할 때 ROOT 기준으로 정한다
    assert main(["--mock", str(tmp_path)]) == 1
    assert "data/" in capsys.readouterr().err
    assert main(["--mock", str(ROOT / "data" / "mock_normal")]) == 1     # 다른 폴더인데 --out 없음
    assert "--out" in capsys.readouterr().err
