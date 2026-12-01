"""리플레이 실행기. 설계: docs/05_evaluation.md · 출력 계약: docs/07_output_contract.md. 백로그: E5-01 (박정현).

python -m eval.replay                          # 엔진(recon.pipeline.run)으로 08-10 ~ 11-23 → out/replay/pipeline/
python -m eval.replay --runner baseline        # 체크박스만 믿는 기준선 → out/replay/baseline/
python -m eval.replay --from 2026-09-01 --to 2026-09-14   # 부분 기간: 개발 · 디버깅 전용 (아래)

→ <out>/<YYYY-MM-DD>/status.json · <out>/manifest.json · <out>/bundle.json

하루마다: 전날 결과(prev) → 판정기(collector, rules, as_of, prev=…, mapper=…) → status.json.
리플레이는 판정하지 않는다. 부르고 · 이어 붙이고 · 쓰기만 한다.

- 판정기는 명시적으로 고른다. 기본은 엔진이고, 엔진이 아직 없으면(E3-06) 조용히 기준선으로 바꾸지 않고 멈춘다.
- 판정기마다 출력 폴더가 다르다. 엔진 결과와 기준선 결과가 서로 덮어쓰지 않는다. manifest 에 runner · mapper 를 남긴다.
- 부분 기간 리플레이는 첫날을 prev=None 으로 시작하므로 history · days_wrong 이 전체 실행과 다르다.
  **채점 · 제출 수치는 전체 기간(08-10 ~ 11-23) 실행 결과만 쓴다** (docs/05 4절).
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import yaml

from eval import baseline, mapper_eval
from recon import pipeline
from recon.collectors import Collector, MockCollector
from recon.knowledge import KnowledgeBase, load_knowledge
from recon.mapper import Mapper, MappingOutcome, PROMPT_VERSION
from recon.output import (SCHEMA_VERSION, Bundle, Manifest, ManifestCase, StatusFile, replay_dir, status_path,
                          write_json)

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "rules" / "evidence_rules.yaml"
DEFAULT_FROM, DEFAULT_TO, DEFAULT_AT = date(2026, 8, 10), date(2026, 11, 23), "18:00"
UNIMPLEMENTED = "E3-06"   # recon.pipeline.run 이 구현 전에 내는 NotImplementedError 메시지

Runner = Callable[..., StatusFile]
RUNNERS: dict[str, Runner] = {"pipeline": pipeline.run, "baseline": baseline.run}


def days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def is_full_range(start: date, end: date) -> bool:
    return (start, end) == (DEFAULT_FROM, DEFAULT_TO)


@dataclass
class _ReplayMapper:
    """매퍼 호출 중 상한으로 차단된 이벤트 수만 추가 집계한다."""

    mapper: Mapper
    meter: mapper_eval.MeteredClient
    blocked_events: int = 0

    @property
    def general_affairs(self):
        return self.mapper.general_affairs

    @property
    def client(self):
        return self.mapper.client

    def map(self, event, **kwargs) -> MappingOutcome:
        before = self.meter.denials
        outcome = self.mapper.map(event, **kwargs)
        if self.meter.denials > before:
            self.blocked_events += 1
            return outcome.model_copy(update={"status": "rejected", "result": None,
                                               "reason_code": "call_budget_exceeded"})
        return outcome


def _rule_signals(node: dict) -> set[str]:
    """이벤트를 다시 평가하지 않고 규칙 노드에 선언된 llm_signal만 모은다."""
    if "llm_signal" in node:
        return {node["llm_signal"]}
    return {signal for key in ("any_of", "all_of") for child in node.get(key, ())
            for signal in _rule_signals(child)}


def _make_mapper(mode: str, kb: KnowledgeBase, max_calls: int, *, rules: dict | None = None
                 ) -> _ReplayMapper | None:
    if max_calls < 0:
        raise ValueError("invalid_max_calls")
    if mode == "none":
        return None
    signals = {rule["id"]: frozenset(
        signal for node in rule.get("evidence", ()) for signal in _rule_signals(node))
        for rule in (rules or {}).get("items", ())}
    client = mapper_eval.make_client(
        mode, allow_live=mode == "live",
        signal_lookup=lambda ref, case, item: signals.get(item, frozenset()))
    meter = mapper_eval.MeteredClient(client, max_calls=max_calls if mode == "live" else None)
    return _ReplayMapper(Mapper(meter, kb, ()), meter)


def replay(collector: Collector, rules: dict, start: date, end: date, *, at: str = DEFAULT_AT,
           runner: Runner, runner_name: str, run_dir: Path, mapper=None, mapper_name: str | None = None,
           knowledge: KnowledgeBase | None = None) -> Bundle:
    """start ~ end 를 하루씩 돌려 run_dir 아래에 날짜별 status.json 과 manifest · bundle 을 쓴다."""
    hh, mm = map(int, at.split(":"))
    results: dict[date, StatusFile] = {}
    prev: StatusFile | None = None
    memo = {}
    if mapper is not None and mapper_name is None:
        mapper_name = f"{mapper.client.model} · {PROMPT_VERSION}"
    for day in days(start, end):
        as_of = datetime.combine(day, time(hh, mm), tzinfo=KST)
        options = {}
        if knowledge is not None:
            options["knowledge"] = knowledge
        if runner is pipeline.run:
            options["memo"] = memo
        status = runner(collector, rules, as_of, prev=prev, mapper=mapper, **options)
        write_json(status, status_path(day, run_dir))
        results[day] = status
        prev = status

    seen: dict[str, str] = {}
    for status in results.values():
        for c in status.cases:
            seen.setdefault(c.case_id, c.name)
    manifest = Manifest(
        schema_version=SCHEMA_VERSION, generated_at=datetime.now(KST), from_=start, to=end, at=at,
        cases=[ManifestCase(case_id=k, name=v) for k, v in seen.items()], dates=list(results),
        runner=runner_name, mapper=mapper_name, rules_version=baseline.rules_version(rules))
    bundle = Bundle(manifest=manifest, days=results)
    write_json(manifest, run_dir / "manifest.json")
    write_json(bundle, run_dir / "bundle.json")
    return bundle


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="채다온 리플레이 → out/replay/<runner>/")
    ap.add_argument("--runner", choices=sorted(RUNNERS), default="pipeline",
                    help="pipeline = recon.pipeline.run (기본) · baseline = 체크박스만 믿는 기준선")
    ap.add_argument("--from", dest="start", type=date.fromisoformat, default=DEFAULT_FROM)
    ap.add_argument("--to", dest="end", type=date.fromisoformat, default=DEFAULT_TO)
    ap.add_argument("--at", default=DEFAULT_AT, help="매일 실행 시각 HH:MM (KST)")
    ap.add_argument("--out", type=Path, help="출력 폴더 (기본 out/replay/<runner>)")
    ap.add_argument("--mapper", choices=("none", "fake", "live"), default="none")
    ap.add_argument("--max-calls", type=int, default=20)
    ap.add_argument("--knowledge", type=Path, default=ROOT / "data/knowledge")
    args = ap.parse_args(argv)
    if args.max_calls < 0 or (args.runner != "pipeline" and args.mapper != "none"):
        print("invalid_mapper_options", file=sys.stderr)
        return 1

    mock = ROOT / "data" / "mock"
    if not (mock / "cases.json").exists():
        print("data/mock 이 없습니다 → python scripts/build_mock_events.py", file=sys.stderr)
        return 1
    if args.end < args.start:
        print("--to 가 --from 보다 앞입니다", file=sys.stderr)
        return 1

    try:
        kb = None
        if args.runner == "pipeline":
            if not args.knowledge.is_dir():
                raise ValueError("knowledge_unavailable")
            kb = load_knowledge(args.knowledge)
            if not kb.docs:
                raise ValueError("knowledge_unavailable")
        collector = MockCollector(mock)
        rules = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
        mapper = _make_mapper(args.mapper, kb, args.max_calls, rules=rules)
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError):
        print("input_or_mapper_unavailable", file=sys.stderr)
        return 1
    run_dir = args.out or replay_dir(args.runner, ROOT / "out")
    if not is_full_range(args.start, args.end):
        print(f"주의: 부분 기간 {args.start} ~ {args.end} — 개발 · 디버깅용. 채점 · 제출은 전체 기간 결과만 쓴다")

    try:
        bundle = replay(collector, rules, args.start, args.end, at=args.at, runner=RUNNERS[args.runner],
                        runner_name=args.runner, run_dir=run_dir, mapper=mapper, knowledge=kb)
    except NotImplementedError as e:
        if args.runner == "pipeline" and str(e) == UNIMPLEMENTED:
            print("recon.pipeline.run 이 아직 구현 전입니다 (E3-06). 기준선으로 보려면: --runner baseline",
                  file=sys.stderr)
            return 2
        raise   # 엔진 안쪽의 다른 미구현은 숨기지 않는다

    if mapper is not None:
        purpose = "기능 검증 (실제 LLM 성과 아님)" if args.mapper == "fake" else "실제 LLM 측정"
        print(f"{purpose} · calls={mapper.meter.total_calls} · blocked_events={mapper.blocked_events}")
    last = bundle.days[max(bundle.days)]
    print(f"판정기: {args.runner} · {len(bundle.days)}일 → {run_dir}")
    for c in last.cases:
        counts = " · ".join(f"{k} {v}" for k, v in c.summary.status.items() if v)
        print(f"  {c.name} {max(bundle.days)}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
