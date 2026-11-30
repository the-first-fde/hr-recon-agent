"""freshness.json 계약 (E8-02 · docs/07 9절). 샘플이 계약을 지키고, 계약이 잘못된 값을 막는지."""

import copy
import json
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from recon.output import (ChangeProposal, ChangeSignal, FreshnessFile, freshness_path, read_freshness,
                          status_path, write_json)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "samples" / "freshness.sample.json"


@pytest.fixture
def sample() -> dict:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def _p(sample, item_id, op=None):
    return next(p for p in sample["proposals"]
                if p["target"]["item_id"] == item_id and (op is None or p["op"] == op))


def _resum(sample):
    s = [ChangeSignal.model_validate(x) for x in sample["signals"]]
    p = [ChangeProposal.model_validate(x) for x in sample["proposals"]]
    sample["summary"] = FreshnessFile.summarize(s, p).model_dump(mode="json")


def test_sample_follows_contract(sample):
    FreshnessFile.model_validate(sample)


def test_sample_matches_v32_base_values(sample):
    # docs/08 6절: 신호 11-18 · 고칠 곳 5 · 소급 채다온 ON-30 · ON-32 기한 11-25
    f = FreshnessFile.model_validate(sample)
    assert [s.signal_id for s in f.signals] == ["05#8-08-1"]
    assert sorted((p.target.item_id, p.op) for p in f.proposals) == [
        ("ON-24", "modify"), ("ON-30", "add"), ("ON-32", "add"), ("ON-46", "modify"), ("ON-47", "modify")]
    retro = sorted((r.name, r.item_id, r.due) for p in f.proposals for r in p.retro)
    assert retro == [("채다온", "ON-30", date(2026, 11, 25)), ("채다온", "ON-32", date(2026, 11, 25))]


def test_roundtrip(tmp_path, sample):
    f = FreshnessFile.model_validate(sample)
    path = freshness_path(date(2026, 11, 19), tmp_path)
    write_json(f, path)
    assert read_freshness(path) == f
    assert path.parent == status_path(date(2026, 11, 19), tmp_path).parent   # status.json 옆


@pytest.mark.parametrize("mutate, match", [
    (lambda s: _p(s, "ON-30").pop("quote"), "Field required"),                       # 키를 빼지 않는다
    (lambda s: _p(s, "ON-30").update(extra=1), "Extra inputs"),
    (lambda s: _p(s, "ON-30").update(evidence_refs=[]), "at least 1"),               # 근거 없는 제안 없음
    (lambda s: _p(s, "ON-30").update(current="x"), "add 는 current=null"),
    (lambda s: _p(s, "ON-24").update(proposed=None), "modify 는 current · proposed"),
    (lambda s: _p(s, "ON-24").update(quote="가" * 61), "at most 60"),
    (lambda s: _p(s, "ON-24").update(judgement="확인 필요"), "reason"),             # 확인 필요엔 이유
    (lambda s: _p(s, "ON-24").update(reason="왜"), "reason"),                        # 확정엔 이유 없음
    (lambda s: _p(s, "ON-24")["reflection"].update(status="고침"), "Input should be"),
    (lambda s: _p(s, "ON-24")["reflection"].update(status="반영하지 않음"), "decision"),
    (lambda s: _p(s, "ON-24")["reflection"].update(checked_on=None), "checked_on=null"),
    (lambda s: _p(s, "ON-24")["check"].update(method="item_presence"), "item_presence 는"),
    (lambda s: _p(s, "ON-30")["check"].update(text="x"), "text 는 method=text"),
    (lambda s: _p(s, "ON-30")["retro"][0].update(due=None), "소급 기한이 없으면"),
    (lambda s: _p(s, "ON-30")["retro"].append(copy.deepcopy(_p(s, "ON-30")["retro"][0])), "retro 가 겹침"),
    (lambda s: _p(s, "ON-30")["target"].update(item_id="ON-3"), "pattern"),
    (lambda s: _p(s, "ON-30").update(signal_id="05#9-99-9"), "signals 에 없음"),
    (lambda s: s["proposals"].reverse(), "proposal_id 순서"),
    (lambda s: s["signals"][0].update(knowledge=None), "확인 필요"),
    (lambda s: s["signals"][0].update(channel="chat", kind="dm"), "개인 메시지"),     # docs/04 S4
    (lambda s: s["signals"][0]["knowledge"].update(effective_to="2026-11-01"), "effective_to"),
    (lambda s: s["summary"]["reflection"].update({"반영됨": 4}), "summary"),
    (lambda s: s["summary"]["retro"].pop("확인 필요"), "키가 모두"),
])
def test_contract_rejects(sample, mutate, match):
    mutate(sample)
    with pytest.raises(ValidationError, match=match):
        FreshnessFile.model_validate(sample)


def test_not_reflected_needs_decision_of_same_proposal(sample):
    p = _p(sample, "ON-47")
    decision = {"proposal_id": p["proposal_id"], "decision": "반영하지 않음", "by": "인사 담당자",
                "at": "2026-11-20T10:00:00+09:00", "note": "AI 교육 담당과 따로 정함",
                "ref": "data/mock/decisions.jsonl#1"}
    p["reflection"] = {"status": "반영하지 않음", "checked_on": None, "observed": None, "decision": decision}
    _resum(sample)
    f = FreshnessFile.model_validate(sample)
    assert f.summary.reflection["반영하지 않음"] == 1

    p["reflection"]["decision"] = dict(decision, proposal_id="onboarding-checklist@2026-11-18/ON-24/modify")
    with pytest.raises(ValidationError, match="decision.proposal_id"):
        FreshnessFile.model_validate(sample)


def test_unconfirmed_signal_and_proposal_with_reason(sample):
    # 지식 판을 못 찾은 신호 · 원본이 기준과 다르게 바뀐 제안은 확인 필요 + 이유 (ADR-007 3 · ADR-006 4)
    sample["signals"][0].update(knowledge=None, judgement="확인 필요", reason="연결된 지식 판 없음")
    p = _p(sample, "ON-47")
    p["reflection"].update(status="확인 필요", observed="비고: 1회차에 승인 도구 안내")
    _p(sample, "ON-30")["retro"][0].update(due=None, status="확인 필요")
    _resum(sample)
    f = FreshnessFile.model_validate(sample)
    assert f.summary.reflection["확인 필요"] == 1 and f.summary.retro["확인 필요"] == 1


def test_remove_op(sample):
    p = _p(sample, "ON-47")
    p.update(op="remove", current="비고: 1회차에 …", proposed=None,
             proposal_id="onboarding-checklist@2026-11-18/ON-47/remove")
    p["check"] = {"method": "item_presence", "item_id": "ON-47", "expect_present": False,
                  "fields": {}, "version": None, "text": None}
    sample["proposals"].sort(key=lambda x: x["proposal_id"])
    FreshnessFile.model_validate(sample)
    p["proposed"] = "x"
    with pytest.raises(ValidationError, match="remove 는"):
        FreshnessFile.model_validate(sample)
