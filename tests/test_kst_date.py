"""판정 날짜는 KST (#62 리뷰). as_of 가 UTC 로 들어와도 「그날」이 하루 밀리지 않는다.

합성 fixture 만 쓴다. 데이터팩이 없어도 돈다.
"""
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from recon.clock import KST, kst_date
from recon.collectors import MockCollector
from recon.models import Case

UTC = timezone.utc
# 2026-09-01 01:00 KST = 2026-08-31 16:00 UTC — as_of.date() 로는 08-31 이 된다
AS_OF_UTC = datetime(2026, 8, 31, 16, 0, tzinfo=UTC)

CASE = Case(case_id="T-1", name="가상 입사자", confirmed_on=date(2026, 9, 1), start_on=date(2026, 9, 7),
            career=False, laptop=True, first_office_day=date(2026, 9, 8), leader="가상 리더", buddy="가상 버디")


def _mock_dir(tmp_path: Path, checks: list[dict]) -> Path:
    (tmp_path / "cases.json").write_text(json.dumps([json.loads(CASE.model_dump_json())], ensure_ascii=False),
                                         encoding="utf-8")
    (tmp_path / "events.jsonl").write_text("", encoding="utf-8")
    (tmp_path / "distractors.jsonl").write_text("", encoding="utf-8")
    (tmp_path / "checklist.jsonl").write_text("\n".join(json.dumps(c) for c in checks), encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("ts, expected", [
    (datetime(2026, 9, 1, 0, 30, tzinfo=KST), date(2026, 9, 1)),
    (datetime(2026, 8, 31, 15, 30, tzinfo=UTC), date(2026, 9, 1)),     # KST 00:30
    (datetime(2026, 9, 1, 14, 59, tzinfo=UTC), date(2026, 9, 1)),      # KST 23:59
    (datetime(2026, 9, 1, 15, 0, tzinfo=UTC), date(2026, 9, 2)),       # KST 다음 날 00:00
])
def test_kst_date(ts, expected):
    assert kst_date(ts) == expected


def test_kst_date_rejects_naive():
    with pytest.raises(ValueError, match="시간대"):
        kst_date(datetime(2026, 9, 1, 12, 0))


def test_cases_counts_confirmation_day_in_kst(tmp_path):
    collector = MockCollector(_mock_dir(tmp_path, []))
    assert AS_OF_UTC.date() == date(2026, 8, 31)                          # 예전 방식이면 빠지던 날
    assert [c.case_id for c in collector.cases(AS_OF_UTC)] == ["T-1"]
    assert collector.cases(AS_OF_UTC - timedelta(hours=2)) == []          # KST 08-31 23:00 은 아직 전


def test_checklist_dates_and_order_use_kst(tmp_path):
    checks = [
        # 문자열 순서와 실제 시각 순서가 다르다: UTC 표기가 먼저 정렬되지만 더 늦은 시각
        {"ts": "2026-09-01T01:00:00+00:00", "item_id": "ON-05", "checked": False},   # KST 10:00
        {"ts": "2026-09-01T09:00:00+09:00", "item_id": "ON-05", "checked": True},    # KST 09:00
        {"ts": "2026-08-31T15:30:00+00:00", "item_id": "ON-06", "checked": True},    # KST 09-01 00:30
    ]
    state = MockCollector(_mock_dir(tmp_path, checks)).checklist_state(CASE, datetime(2026, 9, 1, 18, tzinfo=KST))
    assert state["ON-05"].checked is False                                # 마지막 시각(KST 10:00)이 이긴다
    assert state["ON-06"].checked_on == date(2026, 9, 1)


def test_baseline_uses_kst_day(tmp_path):
    from eval import baseline
    rules = {"version": 1, "template": "v3.1", "items": [
        {"id": "ON-06", "title": "가상 항목", "phase": "입사 전 D-7", "owner": "인사", "tier": "auto", "with": []}]}
    checks = [{"ts": "2026-08-31T15:30:00+00:00", "item_id": "ON-06", "checked": True}]
    status = baseline.run(MockCollector(_mock_dir(tmp_path, checks)), rules, AS_OF_UTC)
    item = status.cases[0].items[0]
    assert item.history[-1].date == date(2026, 9, 1)
    assert item.evidence[0].ts.utcoffset() == timedelta(hours=9)
