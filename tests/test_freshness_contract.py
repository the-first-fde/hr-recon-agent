"""freshness.json 계약 (E8-02 · docs/07 9절). 샘플이 계약을 지키고, 계약이 잘못된 값 · 사후 정보를 막는지."""

import copy
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from recon.output import (ChangeProposal, ChangeSignal, FreshnessFile, freshness_path, normalize_text,
                          read_freshness, status_path, write_json)

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "docs" / "samples" / "freshness"
DAYS = (date(2026, 11, 18), date(2026, 11, 19), date(2026, 11, 23))


def _load(day: date) -> dict:
    return json.loads(freshness_path(day, SAMPLES).read_text(encoding="utf-8"))


@pytest.fixture
def d18() -> dict:
    return _load(DAYS[0])


@pytest.fixture
def d19() -> dict:
    return _load(DAYS[1])


def _p(sample, anchor, doc="onboarding-checklist"):
    return next(p for p in sample["proposals"]
                if p["proposal_id"].startswith(f"{doc}@") and f"/{anchor}/" in p["proposal_id"])


def _resum(sample):
    s = [ChangeSignal.model_validate(x) for x in sample["signals"]]
    p = [ChangeProposal.model_validate(x) for x in sample["proposals"]]
    sample["summary"] = FreshnessFile.summarize(s, p).model_dump(mode="json")


@pytest.mark.parametrize("day", DAYS)
def test_samples_follow_contract(day):
    f = read_freshness(freshness_path(day, SAMPLES))
    assert f.as_of.date() == day


def test_samples_are_generated_by_script():
    # 샘플은 손으로 고치지 않는다: 스크립트를 다시 돌려도 바뀌지 않아야 한다
    before = {d: freshness_path(d, SAMPLES).read_bytes() for d in DAYS}
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_freshness_samples.py")], check=True,
                   capture_output=True)
    assert {d: freshness_path(d, SAMPLES).read_bytes() for d in DAYS} == before


def test_v32_story_across_days():
    # docs/08 6절 기준값: 신호 11-18 · 체크리스트 고칠 곳 5 (수정 3 · 추가 2) · 소급 채다온 · 11-19 반영 · 위키 남음
    f18, f19, f23 = (read_freshness(freshness_path(d, SAMPLES)) for d in DAYS)
    tpl = [p for p in f18.proposals if p.target.doc_id == "onboarding-checklist"]
    assert sorted(((p.target.item_id or ""), p.op) for p in tpl) == [
        ("", "add"), ("", "add"), ("ON-24", "modify"), ("ON-46", "modify"), ("ON-47", "modify")]
    assert {p.reflection.status for p in f18.proposals} == {"남음"}
    assert {(r.name, r.item_id, r.due, r.status) for p in f18.proposals for r in p.retro} == {
        ("채다온", None, None, "확인 필요")}

    new = {p.proposal_id: p.reflection.new_item_id for p in f19.proposals if p.check.method == "new_item"}
    assert sorted(new.values()) == ["ON-30", "ON-32"]
    assert sorted((r.item_id, r.due, r.status) for p in f19.proposals for r in p.retro) == [
        ("ON-30", date(2026, 11, 25), "반영됨"), ("ON-32", date(2026, 11, 25), "반영됨")]
    for f in (f19, f23):
        left = [p for p in f.proposals if p.reflection.status == "남음"]
        assert [(p.target.doc_id, p.target.owner) for p in left] == [("wiki-security", "경영관리 담당")]
    assert [p.proposal_id for p in f18.proposals] == [p.proposal_id for p in f23.proposals]   # 제안 ID 는 날마다 같다


def test_no_hindsight_in_proposals(d18):
    # 11-18 에는 v3.2 가 없다: 새 항목 번호 · 판 표시를 제안 · 기준에 쓰지 않는다
    for p in d18["proposals"]:
        blob = json.dumps({k: p[k] for k in ("proposal_id", "target", "proposed", "check")}, ensure_ascii=False)
        assert "ON-30" not in blob and "ON-32" not in blob and "v3.2" not in blob


def test_roundtrip(tmp_path, d19):
    f = FreshnessFile.model_validate(d19)
    path = freshness_path(DAYS[1], tmp_path)
    write_json(f, path)
    assert read_freshness(path) == f
    assert path.parent == status_path(DAYS[1], tmp_path).parent   # status.json 옆


@pytest.mark.parametrize("raw, expected", [
    ("누가 정한다 (v3.1). 팀 권한은 준다 (v3.2)", "누가 정한다. 팀 권한은 준다"),
    ("  1회차에   안내한다.  ", "1회차에 안내한다"),
    ("( v3 ) 앞", "앞"),
    ("버전 v3.2 는 그대로", "버전 v3.2 는 그대로"),     # 괄호 판 표시만 지운다
])
def test_normalize_text(raw, expected):
    assert normalize_text(raw) == expected


def test_field_contains_matches_after_normalization():
    # E8-06 이 할 비교 그대로: 정규화한 원본 값에 정규화한 기대 문장이 들어 있으면 반영됨
    observed = "누가 초대할지 리더와 버디가 미리 정한다 (v3.1). 팀 페이지 권한은 그 업무를 하는 사람에게만 준다 (v3.2)"
    assert normalize_text("팀 페이지 권한은 그 업무를 하는 사람에게만 준다") in normalize_text(observed)


@pytest.mark.parametrize("mutate, match", [
    (lambda s: _p(s, "ON-24").pop("quote"), "Field required"),                       # 키를 빼지 않는다
    (lambda s: _p(s, "ON-24").update(extra=1), "Extra inputs"),
    (lambda s: _p(s, "ON-24").update(evidence_refs=[]), "at least 1"),               # 근거 없는 제안 없음
    (lambda s: _p(s, "ON-24").update(proposed=None), "modify 는 current · proposed"),
    (lambda s: _p(s, "ON-24").update(quote="가" * 61), "at most 60"),
    (lambda s: _p(s, "ON-24").update(judgement="확인 필요"), "reason"),             # 확인 필요엔 이유
    (lambda s: _p(s, "ON-24").update(reason="왜"), "reason"),                        # 확정엔 이유 없음
    (lambda s: _p(s, "ON-24")["target"].pop("owner"), "Field required"),             # 초안을 받을 사람
    (lambda s: _p(s, "ON-24")["reflection"].update(status="고침"), "Input should be"),
    (lambda s: _p(s, "ON-24")["reflection"].update(status="반영하지 않음"), "decision"),
    (lambda s: _p(s, "ON-24")["reflection"].update(checked_on=None, status="반영됨"), "checked_on=null"),
    (lambda s: _p(s, "ON-24")["check"].update(method="new_item"), "필요한 칸"),
    (lambda s: _p(s, "ON-24")["check"].update(item_id="ON-25"), "check.item_id"),
    (lambda s: _p(s, "ON-24")["check"].update(fields={}), "필요한 칸"),
    (lambda s: _p(s, "new-1")["target"].update(item_id="ON-30"), "항목 ID 를 미리 쓰지 않는다"),   # 사후 정보
    (lambda s: _p(s, "new-1").update(current="x"), "add 는 current=null"),
    (lambda s: _p(s, "new-1")["check"].update(keywords=[]), "필요한 칸"),
    (lambda s: _p(s, "new-1")["check"].update(text="x"), "text 는 method=text"),
    (lambda s: _p(s, "new-1")["check"].update(method="item_presence", keywords=[], item_id="ON-30",
                                              expect_present=True), "항목 ID 를 미리 쓰지 않는다"),
    (lambda s: _p(s, "new-1")["reflection"].update(new_item_id="ON-30"), "new_item_id 는 반영됨"),
    (lambda s: _p(s, "new-1")["retro"][0].update(status="남음"), "소급 기한이 없으면"),
    (lambda s: _p(s, "new-1")["retro"].append(copy.deepcopy(_p(s, "new-1")["retro"][0])), "retro 가 겹침"),
    (lambda s: _p(s, "new-1")["retro"][0].update(item_id="ON-30"), "new_item_id 와 같아야"),
    (lambda s: _p(s, "new-1").update(signal_id="05#9-99-9"), "signals 에 없음"),
    (lambda s: s["proposals"].reverse(), "proposal_id 순서"),
    (lambda s: s["signals"][0].update(knowledge=None), "확인 필요"),
    (lambda s: s["signals"][0].update(channel="chat", kind="dm"), "개인 메시지"),     # docs/04 S4
    (lambda s: s["signals"][0]["knowledge"].update(effective_to="2026-11-01"), "effective_to"),
    (lambda s: s["summary"]["reflection"].update({"남음": 5}), "summary"),
    (lambda s: s["summary"]["retro"].pop("확인 필요"), "키가 모두"),
])
def test_contract_rejects(d18, mutate, match):
    mutate(d18)
    with pytest.raises(ValidationError, match=match):
        FreshnessFile.model_validate(d18)


def test_new_item_reflection_and_retro_ids_must_agree(d19):
    p = _p(d19, "new-1")
    p["retro"][0]["item_id"] = "ON-31"
    with pytest.raises(ValidationError, match="new_item_id 와 같아야"):
        FreshnessFile.model_validate(d19)
    p["retro"][0]["item_id"] = "ON-30"
    p["check"] = {"method": "text", "item_id": None, "expect_present": None, "keywords": [], "fields": {},
                  "version": None, "text": "x"}
    with pytest.raises(ValidationError, match="new_item_id 는 new_item 제안에만"):
        FreshnessFile.model_validate(d19)


def test_not_reflected_needs_decision_of_same_proposal(d19):
    p = _p(d19, "new-1", doc="wiki-security")
    decision = {"proposal_id": p["proposal_id"], "decision": "반영하지 않음", "by": "경영관리 담당",
                "at": "2026-11-20T10:00:00+09:00", "note": "전사 위키는 연말 개편 때 정리",
                "ref": "data/mock/decisions.jsonl#1"}
    p["reflection"].update(status="반영하지 않음", decision=decision)
    _resum(d19)
    assert FreshnessFile.model_validate(d19).summary.reflection["반영하지 않음"] == 1

    p["reflection"]["decision"] = dict(decision, proposal_id="onboarding-checklist@2026-11-18/ON-24/modify")
    with pytest.raises(ValidationError, match="decision.proposal_id"):
        FreshnessFile.model_validate(d19)


def test_unconfirmed_signal_and_proposal_with_reason(d18):
    # 지식 판을 못 찾은 신호 · 원본이 기준과 다르게 바뀐 제안은 확인 필요 + 이유 (ADR-007 3 · ADR-006 4)
    d18["signals"][0].update(knowledge=None, judgement="확인 필요", reason="연결된 지식 판 없음")
    _p(d18, "ON-47")["reflection"].update(status="확인 필요", observed="비고: 1회차에 승인 도구 안내")
    _resum(d18)
    f = FreshnessFile.model_validate(d18)
    assert f.summary.reflection["확인 필요"] == 1 and f.summary.judgement["확정"] == 6


def test_remove_op(d18):
    p = _p(d18, "ON-47")
    p.update(op="remove", current="비고: 1회차에 …", proposed=None,
             proposal_id="onboarding-checklist@2026-11-18/ON-47/remove")
    p["check"] = {"method": "item_presence", "item_id": "ON-47", "expect_present": False, "keywords": [],
                  "fields": {}, "version": None, "text": None}
    d18["proposals"].sort(key=lambda x: x["proposal_id"])
    FreshnessFile.model_validate(d18)
    p["proposed"] = "x"
    with pytest.raises(ValidationError, match="remove 는"):
        FreshnessFile.model_validate(d18)


def test_knowledge_ref_is_built_from_knowledge_doc(tmp_path):
    # 출력의 doc_id 는 KnowledgeDoc.id 와 같은 값이다 (docs/08 6절). 엔진은 KnowledgeRef.of(doc) 로 만든다
    from recon.knowledge import parse_knowledge_file
    from recon.output import KnowledgeRef
    path = tmp_path / "guide.md"
    path.write_text("---\nid: ai-security-guide\nkind: policy\ntitle: t\nsource: s\nversion: '2026-11-18'\n"
                    "effective_from: '2026-11-18'\neffective_to: null\nitem_ids: []\naccess_scope: llm_allowed\n"
                    "---\n본문\n", encoding="utf-8")
    doc = parse_knowledge_file(path)
    ref = KnowledgeRef.of(doc)
    assert (ref.doc_id, ref.version, ref.effective_from, ref.effective_to) == (
        doc.id, doc.version, doc.effective_from, doc.effective_to)
    sample = read_freshness(freshness_path(DAYS[0], SAMPLES))
    assert sample.signals[0].knowledge == ref
