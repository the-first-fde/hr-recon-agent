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
from recon.output import read_status, replay_dir, status_path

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
    assert after.runner == "baseline" and not item(after, "ON-38").suggestions


def test_replay_writes_days_manifest_bundle(tmp_path):
    run_dir = replay_dir("baseline", tmp_path)
    bundle = replay(FakeCollector(), RULES, date(2026, 9, 12), date(2026, 9, 15), runner=baseline.run,
                    runner_name="baseline", run_dir=run_dir)
    assert list(bundle.days) == [date(2026, 9, d) for d in (12, 13, 14, 15)]
    assert run_dir == tmp_path / "replay" / "baseline"                     # 판정기별 폴더 (#6 리뷰)
    assert (run_dir / "manifest.json").exists() and (run_dir / "bundle.json").exists()
    assert (bundle.manifest.runner, bundle.manifest.mapper) == ("baseline", None)
    day = read_status(status_path(date(2026, 9, 15), run_dir))
    assert day.runner == "baseline"
    assert day.as_of == datetime(2026, 9, 15, 18, tzinfo=KST)
    on38 = next(i for i in day.cases[0].items if i.item_id == "ON-38")
    assert [h.date for h in on38.history] == [date(2026, 9, 12), date(2026, 9, 14)]   # 바뀐 날만 쌓인다
    assert [h.checked for h in on38.history] == [False, True]


@pytest.mark.skipif(not (ROOT / "data" / "mock" / "cases.json").exists(),
                    reason="data/mock 없음: python scripts/build_mock_events.py")
def test_full_replay_with_mock_data(tmp_path):
    from recon.collectors import MockCollector
    bundle = replay(MockCollector(ROOT / "data" / "mock"), RULES, date(2026, 8, 10), date(2026, 11, 23),
                    runner=baseline.run, runner_name="baseline", run_dir=tmp_path)
    assert len(bundle.days) == 106
    last = bundle.days[date(2026, 11, 23)].cases[0]
    assert last.name == "채다온"
    assert last.summary.status["완료"] == 47            # checklist.jsonl 47건 = 체크박스만 믿으면 완료
    on38 = next(i for i in bundle.days[date(2026, 9, 13)].cases[0].items if i.item_id == "ON-38")
    assert on38.status == "예정"                         # 체크박스만 보면 09-14 전까지 안 끝난 것처럼 보인다


def test_mapper_is_passed_to_runner(tmp_path):
    # #6 리뷰: replay 도 mapper 를 받아 판정기에 넘긴다 (등급 B 평가용)
    seen = []

    def spy(collector, rules, as_of, *, prev=None, mapper=None):
        seen.append(mapper)
        return baseline.run(collector, rules, as_of, prev=prev)

    marker = object()
    bundle = replay(FakeCollector(), RULES, date(2026, 9, 1), date(2026, 9, 2), runner=spy, runner_name="pipeline",
                    run_dir=tmp_path, mapper=marker, mapper_name="fake-mapper")
    assert seen == [marker, marker] and bundle.manifest.mapper == "fake-mapper"


def test_unimplemented_pipeline_stops_instead_of_falling_back(monkeypatch, capsys):
    # #6 리뷰: 엔진이 없을 때 조용히 기준선으로 바꾸지 않는다
    from eval import replay as replay_mod
    if not (ROOT / "data" / "mock" / "cases.json").exists():
        pytest.skip("data/mock 없음")

    def unimplemented_runner(*args, **kwargs):
        raise NotImplementedError("E3-06")

    monkeypatch.setitem(replay_mod.RUNNERS, "pipeline", unimplemented_runner)
    assert replay_mod.main(["--from", "2026-09-01", "--to", "2026-09-01"]) == 2
    assert "--runner baseline" in capsys.readouterr().err


def test_missing_required_mock_file_fails(tmp_path):
    from recon.collectors import MockCollector
    (tmp_path / "cases.json").write_text("[]", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="events.jsonl"):
        MockCollector(tmp_path)


@pytest.mark.parametrize("runner_name", ["baseline", "pipeline"])
def test_replay_writes_daily_reports_with_missing_templates(tmp_path, monkeypatch, runner_name):
    from recon import report
    from recon import pipeline

    def missing():
        raise FileNotFoundError("synthetic missing template")

    monkeypatch.setattr(report, "load_templates", missing)
    runner = baseline.run if runner_name == "baseline" else pipeline.run
    replay(FakeCollector(), RULES, date(2026, 9, 12), date(2026, 9, 13), runner=runner,
           runner_name=runner_name, run_dir=tmp_path)
    for day in (date(2026, 9, 12), date(2026, 9, 13)):
        assert status_path(day, tmp_path).exists()
        text = (tmp_path / day.isoformat() / "report.md").read_text(encoding="utf-8")
        assert "템플릿을 읽지 못함" in text
        assert f"runner: {runner_name}" in text
