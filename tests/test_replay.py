"""리플레이 실행기 (eval/replay.py) · 기준선 판정기 (eval/baseline.py). 백로그: E5-01.

앞쪽 테스트는 가짜 수집기로 돌아 데이터팩이 없어도 된다. 마지막 테스트만 data/mock 이 필요하다.
"""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from eval import baseline
from eval.replay import replay
from recon.models import Case, CheckState
from recon.output import read_status, status_path

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
RULES = yaml.safe_load((ROOT / "rules" / "evidence_rules.yaml").read_text(encoding="utf-8"))


class FakeCollector:
    """입사자 1명, ON-38 만 09-14 에 체크되는 수집기."""

    case = Case(case_id="T-1", name="가상 입사자", confirmed_on=date(2026, 8, 10), start_on=date(2026, 9, 1),
                career=False, laptop=True, first_office_day=date(2026, 9, 3), leader="리더",
                template_history=[{"from": "2026-08-10", "version": "v3"}, {"from": "2026-09-03", "version": "v3.1"}])

    def cases(self, as_of):
        return [self.case]

    def events(self, case, since, until):
        return []

    def checklist_state(self, case, as_of):
        if as_of.date() >= date(2026, 9, 14):
            return {"ON-38": CheckState(item_id="ON-38", checked=True, checked_on=date(2026, 9, 14))}
        return {}


def test_baseline_trusts_checkbox_only():
    before = baseline.run(FakeCollector(), RULES, datetime(2026, 9, 13, 18, tzinfo=KST))
    after = baseline.run(FakeCollector(), RULES, datetime(2026, 9, 14, 18, tzinfo=KST), prev=before)
    item = lambda s, i: next(x for x in s.cases[0].items if x.item_id == i)  # noqa: E731
    assert item(before, "ON-38").status == "예정"
    assert item(after, "ON-38").status == "완료"
    assert item(after, "ON-38").completed_on == date(2026, 9, 14)
    assert [h.status for h in item(after, "ON-38").history] == ["예정", "완료"]
    assert all(not i.mismatch and i.days_wrong == 0 for i in after.cases[0].items)   # 대사는 엔진의 몫
    assert len(after.cases[0].items) == 56
    assert after.cases[0].template_version == "v3.1"
    assert "baseline" in after.rules_version


def test_replay_writes_days_manifest_bundle(tmp_path):
    bundle = replay(FakeCollector(), RULES, date(2026, 9, 12), date(2026, 9, 15), runner=baseline.run,
                    out_dir=tmp_path)
    assert list(bundle.days) == [date(2026, 9, d) for d in (12, 13, 14, 15)]
    assert (tmp_path / "replay" / "manifest.json").exists()
    assert (tmp_path / "replay" / "bundle.json").exists()
    day = read_status(status_path(date(2026, 9, 15), tmp_path))
    assert day.as_of == datetime(2026, 9, 15, 18, tzinfo=KST)
    on38 = next(i for i in day.cases[0].items if i.item_id == "ON-38")
    assert [h.date for h in on38.history] == [date(2026, 9, 12), date(2026, 9, 14)]   # 바뀐 날만 쌓인다


@pytest.mark.skipif(not (ROOT / "data" / "mock" / "cases.json").exists(),
                    reason="data/mock 없음: python scripts/build_mock_events.py")
def test_full_replay_with_mock_data(tmp_path):
    from recon.collectors import MockCollector
    bundle = replay(MockCollector(ROOT / "data" / "mock"), RULES, date(2026, 8, 10), date(2026, 11, 23),
                    runner=baseline.run, out_dir=tmp_path)
    assert len(bundle.days) == 106
    last = bundle.days[date(2026, 11, 23)].cases[0]
    assert last.name == "채다온"
    assert last.summary.status["완료"] == 47            # checklist.jsonl 47건 = 체크박스만 믿으면 완료
    on38 = next(i for i in bundle.days[date(2026, 9, 13)].cases[0].items if i.item_id == "ON-38")
    assert on38.status == "예정"                         # 체크박스만 보면 09-14 전까지 안 끝난 것처럼 보인다
