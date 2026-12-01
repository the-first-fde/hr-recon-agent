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


def test_unimplemented_pipeline_stops_instead_of_falling_back(monkeypatch, capsys, cli_inputs):
    # #6 리뷰: 엔진이 없을 때 조용히 기준선으로 바꾸지 않는다
    from eval import replay as replay_mod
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


@pytest.fixture
def cli_inputs(tmp_path, monkeypatch):
    import json
    from eval import replay as mod
    from recon.knowledge import KnowledgeBase, KnowledgeDoc
    mock = tmp_path / "data/mock"
    mock.mkdir(parents=True)
    (mock / "cases.json").write_text(json.dumps([json.loads(FakeCollector.case.model_dump_json())]))
    for filename in ("events.jsonl", "distractors.jsonl", "checklist.jsonl"):
        (mock / filename).write_text("")
    kb_dir = tmp_path / "data/knowledge"
    kb_dir.mkdir()
    kb = KnowledgeBase((KnowledgeDoc(
        id="onboarding-checklist", kind="template", title="합성 양식", source="synthetic",
        version="v3", effective_from="2026-07-01", item_ids=("ON-01",),
        access_scope="code_only", body="합성 양식", path=kb_dir / "template.md"),))
    meta = kb.docs[0].model_dump(mode="json", exclude={"body", "path"})
    (kb_dir / "template.md").write_text("---\n" + yaml.safe_dump(meta) + "---\n합성 양식")
    rules = dict(version=1, template="v3", roles={}, items=[dict(
        id="ON-01", title="합성 항목", phase="첫 주", owner="인사", tier="auto",
        condition=None, due="D+3", evidence=[dict(role="blocker", channel="chat",
                                                   kind="space_post", llm_signal="blocker")])])
    rule_path = tmp_path / "rules.yaml"
    rule_path.write_text(yaml.safe_dump(rules))
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "RULES_PATH", rule_path)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return mod, tmp_path, kb, rules


@pytest.mark.parametrize("mode", ["none", "fake"])
def test_cli_modes_knowledge_and_safe_output(cli_inputs, mode, capsys, caplog):
    import json
    import logging
    caplog.set_level(logging.INFO)
    mod, root, kb, rules = cli_inputs
    marker = "BODY_SENTINEL_" * 10
    event = dict(ts="2026-09-01T12:00:00+09:00", channel="chat", kind="space_post",
                 actor=FakeCollector.case.name, text="합성 인용 " + marker, ref="synthetic:space")
    (root / "data/mock/events.jsonl").write_text(json.dumps(event, ensure_ascii=False))
    assert mod.main(["--from", "2026-09-01", "--to", "2026-09-02", "--mapper", mode]) == 0
    output = capsys.readouterr()
    manifest = json.loads((root / "out/replay/pipeline/manifest.json").read_text())
    assert manifest["mapper"] == (None if mode == "none" else "fake-deterministic · map_message.v2")
    text = "".join(p.read_text() for p in (root / "out").rglob("*.json"))
    assert marker not in text + output.out + output.err + caplog.text
    day = json.loads((root / "out/replay/pipeline/2026-09-01/status.json").read_text())
    item = day["cases"][0]["items"][0]
    assert bool(item["evidence"]) == (mode == "fake")
    if mode == "fake":
        assert item["mismatch"] == ["막힘 신호"]
        assert "기능 검증" in output.out
        assert "calls=1" in output.out


@pytest.mark.parametrize("failure", ["missing", "corrupt", "empty"])
def test_cli_knowledge_failure_stops_without_output(cli_inputs, failure, capsys):
    mod, root, kb, rules = cli_inputs
    doc = root / "data/knowledge/template.md"
    if failure in {"missing", "empty"}:
        doc.unlink()
        if failure == "missing":
            doc.parent.rmdir()
    else:
        doc.write_text("SENSITIVE_SENTINEL")
    assert mod.main(["--from", "2026-09-01", "--to", "2026-09-01"]) != 0
    assert not (root / "out").exists()
    assert "SENSITIVE_SENTINEL" not in capsys.readouterr().err


def test_cli_live_missing_key_never_constructs_client(cli_inputs, monkeypatch):
    from eval import mapper_eval
    mod, root, kb, rules = cli_inputs
    def forbidden():
        pytest.fail("must check key before creating live client")
    monkeypatch.setattr(mapper_eval, "AnthropicClient", forbidden)
    assert mod.main(["--mapper", "live"]) != 0
    assert not (root / "out").exists()


def test_live_budget_including_retry_uses_fake_client(cli_inputs, monkeypatch, capsys):
    import json
    from eval import mapper_eval
    mod, root, kb, rules = cli_inputs
    class Client:
        model = "synthetic-live"
        calls = 0
        def complete(self, system, user):
            self.calls += 1
            return "INVALID_RAW_SENTINEL"
    client = Client()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-only")
    monkeypatch.setattr(mapper_eval, "AnthropicClient", lambda: client)
    events = [dict(ts=f"2026-09-01T{hour}:00:00+09:00", channel="chat", kind="space_post",
                   actor=FakeCollector.case.name, text="합성 인용", ref=f"synthetic:{hour}")
              for hour in (10, 11)]
    (root / "data/mock/events.jsonl").write_text("\n".join(json.dumps(e) for e in events))
    assert mod.main(["--from", "2026-09-01", "--to", "2026-09-02",
                     "--mapper", "live", "--max-calls", "1"]) == 0
    assert client.calls == 1
    assert "blocked_events=2" in capsys.readouterr().out
    assert "INVALID_RAW_SENTINEL" not in (root / "out/replay/pipeline/bundle.json").read_text()


@pytest.mark.parametrize("limit,expected_calls,blocked", [(None, 20, 5), ("0", 0, 25)])
def test_replay_default_and_zero_budget(cli_inputs, monkeypatch, capsys, limit, expected_calls, blocked):
    import json
    from eval import mapper_eval
    mod, root, kb, rules = cli_inputs
    class Client:
        model = "synthetic-budget"
        calls = 0
        def complete(self, system, user):
            self.calls += 1
            return json.dumps(dict(case=FakeCollector.case.name, item_id="ON-01", signal="blocker",
                                   confidence=0.9, quote="합성 인용", reason="합성 검증"))
    client = Client()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-only")
    monkeypatch.setattr(mapper_eval, "AnthropicClient", lambda: client)
    events = [dict(ts=f"2026-09-01T12:{minute:02d}:00+09:00", channel="chat", kind="space_post",
                   actor=FakeCollector.case.name, text="합성 인용", ref=f"synthetic:{minute}")
              for minute in range(25)]
    (root / "data/mock/events.jsonl").write_text("\n".join(json.dumps(e) for e in events))
    args = ["--from", "2026-09-01", "--to", "2026-09-02", "--mapper", "live"]
    if limit is not None:
        args += ["--max-calls", limit]
    assert mod.main(args) == 0
    assert client.calls == expected_calls
    assert f"blocked_events={blocked}" in capsys.readouterr().out
    manifest = json.loads((root / "out/replay/pipeline/manifest.json").read_text())
    assert manifest["mapper"] == "synthetic-budget · map_message.v2"


def test_custom_knowledge_is_passed_to_runner(cli_inputs, monkeypatch):
    mod, root, kb, rules = cli_inputs
    custom = root / "custom-knowledge"
    (root / "data/knowledge").rename(custom)
    seen = []
    def spy(collector, rules, as_of, **kwargs):
        seen.append(kwargs["knowledge"])
        return mod.pipeline.run(collector, rules, as_of, **kwargs)
    monkeypatch.setitem(mod.RUNNERS, "pipeline", spy)
    assert mod.main(["--from", "2026-09-01", "--to", "2026-09-01", "--knowledge", str(custom)]) == 0
    assert len(seen) == 1 and seen[0].docs[0].path == custom / "template.md"


def test_invalid_cap_exits_before_loading(cli_inputs, monkeypatch):
    mod, root, kb, rules = cli_inputs
    monkeypatch.setattr(mod, "MockCollector", lambda *a: pytest.fail("must not load input"))
    assert mod.main(["--max-calls", "-1"]) != 0


@pytest.mark.parametrize("signals", [("blocker",), ("done",), ("blocker", "done")])
@pytest.mark.parametrize("nested", [False, True])
def test_fake_signal_uses_rules_without_recomputing_candidates(cli_inputs, monkeypatch, signals, nested):
    from recon.context import CandidateItem
    from recon.models import Event
    from recon.retriever import RetrievalQuery
    mod, root, kb, rules = cli_inputs
    nodes = [dict(role=signal, channel="chat", kind="space_post", after="start", llm_signal=signal)
             for signal in signals]
    rules["items"][0]["evidence"] = [
        dict(role="start", channel="gmail", kind="received"),
        *([dict(role="blocker", any_of=nodes)] if nested else nodes)]
    mapper = mod._make_mapper("fake", kb, 20, rules=rules)
    def forbidden(*args, **kwargs):
        pytest.fail("mapper wrapper must not recompute pipeline candidates")
    monkeypatch.setattr(mod.pipeline, "candidates_for", forbidden)
    event = Event(ts="2026-09-01T12:00:00+09:00", channel="chat", kind="space_post",
                  actor=FakeCollector.case.name, text="합성 인용", ref="synthetic:current")
    # start 메일은 파이프라인의 후보 평가에만 쓰이고 매퍼의 chat 이력에는 없다.
    outcome = mapper.map(event, cases=[FakeCollector.case],
                         candidates=[CandidateItem(item_id="ON-01", name="합성 항목", owner="인사")],
                         history=[], query=RetrievalQuery(item_ids=("ON-01",)),
                         as_of=event.ts.date())
    if len(signals) == 1:
        assert outcome.status == "accepted"
        assert outcome.result.signal == signals[0]
    else:
        assert outcome.status == "rejected" and outcome.reason_code == "no_candidate"
    assert mapper.meter.total_calls == 1


def test_mapper_eval_uses_shared_event_helpers():
    from eval import mapper_eval
    from recon import pipeline
    assert mapper_eval._timestamp is pipeline._timestamp
    assert mapper_eval._answer_marker is pipeline._answer_marker


@pytest.mark.parametrize("error_type", [ValueError, TypeError, KeyError, OSError])
def test_replay_execution_errors_propagate_with_traceback(cli_inputs, monkeypatch, capsys, error_type):
    mod, root, kb, rules = cli_inputs
    def broken_runner(*args, **kwargs):
        raise error_type("synthetic_execution_failure")
    monkeypatch.setitem(mod.RUNNERS, "pipeline", broken_runner)
    with pytest.raises(error_type) as caught:
        mod.main(["--from", "2026-09-01", "--to", "2026-09-01"])
    import traceback
    assert "broken_runner" in [frame.name for frame in traceback.extract_tb(caught.value.__traceback__)]
    output = capsys.readouterr()
    assert "synthetic_execution_failure" not in output.out + output.err


def test_replay_mapper_preserves_budget_outcome_and_event_count(cli_inputs):
    from recon.context import CandidateItem
    from recon.models import Event
    from recon.retriever import RetrievalQuery
    mod, root, kb, rules = cli_inputs
    mapper = mod._make_mapper("fake", kb, 20, rules=rules)
    mapper.meter.max_calls = 1
    event = Event(ts="2026-09-01T12:00:00+09:00", channel="chat", kind="space_post",
                  actor=FakeCollector.case.name, text="합성 인용", ref="synthetic:budget")
    options = dict(cases=[FakeCollector.case], candidates=[CandidateItem(
        item_id="ON-01", name="합성 항목", owner="인사")], history=[],
        query=RetrievalQuery(item_ids=("ON-01",)), as_of=event.ts.date())
    first = mapper.map(event, **options)
    assert first.status == "accepted" and mapper.blocked_events == 0
    blocked = mapper.map(event.model_copy(update={"ref": "synthetic:blocked"}), **options)
    assert (blocked.status, blocked.result, blocked.reason_code) == (
        "rejected", None, "call_budget_exceeded")
    assert mapper.blocked_events == 1
    filtered = mapper.map(event.model_copy(update={"kind": "dm"}), **options)
    assert filtered.status == "filtered" and filtered.reason_code == "not_mappable"
    assert mapper.blocked_events == 1
    assert mapper.meter.total_calls == 1 and mapper.meter.denials == 2
