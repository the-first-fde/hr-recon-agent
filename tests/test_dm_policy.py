"""docs/04 S4: 챗 개인 메시지(DM)는 수집 · 규칙 · 매핑 · 출력 어디에도 들어가지 않는다 (#10 · PR #38 리뷰).

앞쪽 테스트는 합성 fixture 로 돌아 데이터팩이 없어도 된다. 뒤쪽은 data/mock 이 필요하다.
"""
import inspect
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from recon import mapper
from recon.collectors import MockCollector, is_collectable
from recon.models import Case, Event

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "data" / "mock"
RULES = yaml.safe_load((ROOT / "rules" / "evidence_rules.yaml").read_text(encoding="utf-8"))

CASE = Case(case_id="T-1", name="가상 입사자", confirmed_on=date(2026, 8, 10), start_on=date(2026, 9, 1),
            career=False, laptop=True, first_office_day=date(2026, 9, 3), leader="가상 리더", buddy="가상 버디")


def _event(kind: str, ref: str, text: str, hour: int = 12) -> dict:
    return {"ts": datetime(2026, 9, 3, hour, tzinfo=KST).isoformat(), "channel": "chat", "kind": kind,
            "actor": "가상 총무", "target": "인사 담당자" if kind == "dm" else "입사자 온보딩",
            "title": None, "text": text, "ref": ref, "source": "synthetic"}


# 합성 DM fixture: 이름이 들어 있고 상대도 총무 · 리더라 예전 S4 ①②로는 읽혔을 메시지들
DM_FIXTURE = [
    _event("dm", "fx-dm-1", "가상 입사자님 4대보험 신고 완료했습니다", 12),
    _event("dm", "fx-dm-2", "신고 완료했습니다", 13),
]
SPACE_FIXTURE = [_event("space_post", "fx-space-1", "가상 입사자 팀 업무 페이지가 열리지 않습니다", 14)]


def _mock_dir(tmp_path: Path) -> Path:
    (tmp_path / "cases.json").write_text(json.dumps([json.loads(CASE.model_dump_json())], ensure_ascii=False),
                                         encoding="utf-8")
    (tmp_path / "events.jsonl").write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in DM_FIXTURE[:1] + SPACE_FIXTURE), encoding="utf-8")
    (tmp_path / "distractors.jsonl").write_text(json.dumps(DM_FIXTURE[1], ensure_ascii=False), encoding="utf-8")
    (tmp_path / "checklist.jsonl").write_text("", encoding="utf-8")
    return tmp_path


def test_collector_drops_dm_even_if_input_has_it(tmp_path):
    got = MockCollector(_mock_dir(tmp_path)).events(CASE, datetime(2026, 8, 1, tzinfo=KST),
                                                     datetime(2026, 12, 1, tzinfo=KST))
    assert [e.ref for e in got] == ["fx-space-1"]


def test_is_collectable_blocks_only_chat_dm():
    assert not is_collectable(Event.model_validate(DM_FIXTURE[0]))
    assert is_collectable(Event.model_validate(SPACE_FIXTURE[0]))


def test_no_rule_can_match_dm():
    # 규칙 어디에도 kind: dm 이 없다 (test_rules 와 같은 검사를 규칙 · 출력 경로 쪽에서 한 번 더)
    assert '"dm"' not in json.dumps(RULES, ensure_ascii=False, default=str)


def test_mapper_rejects_dm_before_llm():
    # LLM 입력으로 가는 길은 should_map 하나뿐이다. E4-02(#35) 가 머지되기 전 뼈대에서는 건너뛴다
    if len(inspect.signature(mapper.should_map).parameters) < 3:
        pytest.skip("should_map 은 E4-02(#35) 에서 구현")
    for raw in DM_FIXTURE:
        assert mapper.should_map(Event.model_validate(raw), CASE, ["가상 총무"]) is False


needs_mock = pytest.mark.skipif(not (MOCK / "events.jsonl").exists(),
                                reason="data/mock 없음: python scripts/build_mock_events.py")


def _jsonl(name: str) -> list[dict]:
    return [json.loads(l) for l in (MOCK / name).read_text(encoding="utf-8").splitlines() if l.strip()]


@needs_mock
def test_agent_inputs_have_no_dm_and_fixture_is_separate():
    assert all(e["kind"] != "dm" for name in ("events.jsonl", "distractors.jsonl") for e in _jsonl(name))
    blocked = _jsonl("blocked_dm.jsonl")
    assert blocked and all(e["channel"] == "chat" and e["kind"] == "dm" for e in blocked)
    assert "dis#05" in {e["ref"] for e in blocked}       # 9/30 퇴사자 건 「신고 완료했습니다」


@needs_mock
def test_rules_never_pick_dm_even_when_injected():
    # 차단된 DM 을 일부러 섞어 넣어도 증거 · 후보(rejected)에 오르지 않는다
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_rules as cr
    rules, case, events, labels, checks, _ = cr.load()
    for e in _jsonl("blocked_dm.jsonl"):
        e["_ts"] = datetime.fromisoformat(e["ts"])
        events.append(e)
    events.sort(key=lambda e: e["_ts"])
    blocked = {e["ref"] for e in _jsonl("blocked_dm.jsonl")}
    ctx = cr.Ctx(rules, case)
    for item in rules["items"]:
        found, rejected = cr.evaluate(item, events, ctx, labels, checks)
        seen = {ev["ref"] for _, evs in found.values() for ev in evs} | {e["ref"] for e in rejected}
        assert not (seen & blocked), item["id"]


@needs_mock
@pytest.mark.parametrize("runner_name", ["baseline", "pipeline"])
def test_replay_outputs_carry_no_dm(tmp_path, runner_name):
    from eval.replay import RUNNERS, replay
    blocked = {e["ref"] for e in _jsonl("blocked_dm.jsonl")}
    try:
        bundle = replay(MockCollector(MOCK), RULES, date(2026, 8, 10), date(2026, 11, 23),
                        runner=RUNNERS[runner_name], runner_name=runner_name, run_dir=tmp_path)
    except NotImplementedError:
        pytest.skip(f"{runner_name} 미구현 (E3-06)")
    for status in bundle.days.values():
        for case in status.cases:
            for item in case.items:
                for ev in item.evidence:
                    assert not (ev.channel == "chat" and ev.kind == "dm"), (item.item_id, ev.ref)
                    assert ev.ref not in blocked, (item.item_id, ev.ref)
