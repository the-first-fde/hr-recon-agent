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
import logging
import sys
from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import yaml

from eval import baseline
from recon import pipeline
from recon.collectors import Collector, MockCollector
from recon.drafter import PROMPT_VERSION, CachedClient, Drafter
from recon.drafter import AnthropicDraftClient as AnthropicClient
from recon.knowledge import KnowledgeBase, KnowledgeError, load_knowledge
from recon.proposals import build_freshness
from recon.reflection import DEFAULT_DECISIONS, load_decisions
from recon.output import (SCHEMA_VERSION, Bundle, Manifest, ManifestCase, StatusFile, replay_dir, status_path,
                          freshness_path, write_json)
from recon.report import report_path, write_report

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "rules" / "evidence_rules.yaml"
DEFAULT_FROM, DEFAULT_TO, DEFAULT_AT = date(2026, 8, 10), date(2026, 11, 23), "18:00"
UNIMPLEMENTED = "E3-06"   # recon.pipeline.run 이 구현 전에 내는 NotImplementedError 메시지
_LOG = logging.getLogger(__name__)

Runner = Callable[..., StatusFile]
RUNNERS: dict[str, Runner] = {"pipeline": pipeline.run, "baseline": baseline.run}


def days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def is_full_range(start: date, end: date) -> bool:
    return (start, end) == (DEFAULT_FROM, DEFAULT_TO)


def replay(collector: Collector, rules: dict, start: date, end: date, *, at: str = DEFAULT_AT,
           runner: Runner, runner_name: str, run_dir: Path, mapper=None, mapper_name: str | None = None,
           drafter: Drafter | None = None, kb: KnowledgeBase | None = None,
           decisions_path: Path | None = None) -> Bundle:
    """start ~ end 를 하루씩 돌려 run_dir 아래에 날짜별 status.json 과 manifest · bundle 을 쓴다."""
    hh, mm = map(int, at.split(":"))
    results: dict[date, StatusFile] = {}
    prev: StatusFile | None = None
    prev_freshness = None
    if drafter is not None:
        print(f"Drafter: {drafter.client.model} · {PROMPT_VERSION}")
    for day in days(start, end):
        as_of = datetime.combine(day, time(hh, mm), tzinfo=KST)
        status = runner(collector, rules, as_of, prev=prev, mapper=mapper)
        write_json(status, status_path(day, run_dir))
        write_report(status, report_path(day, run_dir))
        results[day] = status
        prev = status
        if kb is not None:
            try:
                prev_freshness = build_freshness(
                    collector, rules, kb, as_of, prev=prev_freshness, drafter=drafter,
                    runner=runner_name, rules_version=baseline.rules_version(rules),
                    decisions=load_decisions(decisions_path if decisions_path is not None
                                             else ROOT / DEFAULT_DECISIONS, as_of))
            except (KnowledgeError, ValueError) as error:
                _LOG.warning("freshness_build_failed exception=%s", type(error).__name__)
                continue
            if prev_freshness is not None:
                write_json(prev_freshness, freshness_path(day, run_dir))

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


def _arguments(argv):
    ap = argparse.ArgumentParser(description="채다온 리플레이 → out/replay/<runner>/")
    ap.add_argument("--runner", choices=sorted(RUNNERS), default="pipeline",
                    help="pipeline = recon.pipeline.run (기본) · baseline = 체크박스만 믿는 기준선")
    ap.add_argument("--from", dest="start", type=date.fromisoformat, default=DEFAULT_FROM)
    ap.add_argument("--to", dest="end", type=date.fromisoformat, default=DEFAULT_TO)
    ap.add_argument("--at", default=DEFAULT_AT, help="매일 실행 시각 HH:MM (KST)")
    ap.add_argument("--out", type=Path, help="출력 폴더 (기본 out/replay/<runner>)")
    ap.add_argument("--drafter", choices=("none", "cached", "anthropic"), default="none",
                    help="수정 초안: none(기본) · cached(로컬 캐시만) · anthropic(호출 후 캐시)")
    ap.add_argument("--knowledge", type=Path, default=ROOT / "data" / "knowledge",
                    help="지식 폴더 (없으면 freshness 생략)")
    ap.add_argument("--decisions", type=Path, default=ROOT / DEFAULT_DECISIONS,
                    help="담당자의 반영하지 않음 결정 JSONL")
    return ap.parse_args(argv)


def _make_drafter(mode: str) -> Drafter | None:
    if mode == "none":
        return None
    inner = AnthropicClient() if mode == "anthropic" else None
    return Drafter(CachedClient(inner, ROOT / "data" / "mock" / "llm_cache"))


def _load_freshness_knowledge(path: Path) -> KnowledgeBase | None:
    if not path.is_dir():
        return None
    try:
        return load_knowledge(path)
    except (KnowledgeError, ValueError) as error:
        _LOG.warning("freshness_knowledge_failed exception=%s", type(error).__name__)
        return None


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    decisions_path = args.decisions.resolve()
    if not decisions_path.is_relative_to((ROOT / "data").resolve()):
        print("--decisions 는 저장소 data/ 아래 경로여야 합니다", file=sys.stderr)
        return 1

    mock = ROOT / "data" / "mock"
    if not (mock / "cases.json").exists():
        print("data/mock 이 없습니다 → python scripts/build_mock_events.py", file=sys.stderr)
        return 1
    if args.end < args.start:
        print("--to 가 --from 보다 앞입니다", file=sys.stderr)
        return 1

    collector = MockCollector(mock)
    rules = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
    run_dir = args.out or replay_dir(args.runner, ROOT / "out")
    if not is_full_range(args.start, args.end):
        print(f"주의: 부분 기간 {args.start} ~ {args.end} — 개발 · 디버깅용. 채점 · 제출은 전체 기간 결과만 쓴다")

    try:
        bundle = replay(collector, rules, args.start, args.end, at=args.at, runner=RUNNERS[args.runner],
                        runner_name=args.runner, run_dir=run_dir, drafter=_make_drafter(args.drafter),
                        kb=_load_freshness_knowledge(args.knowledge), decisions_path=decisions_path)
    except NotImplementedError as e:
        if args.runner == "pipeline" and str(e) == UNIMPLEMENTED:
            print("recon.pipeline.run 이 아직 구현 전입니다 (E3-06). 기준선으로 보려면: --runner baseline",
                  file=sys.stderr)
            return 2
        raise   # 엔진 안쪽의 다른 미구현은 숨기지 않는다

    last = bundle.days[max(bundle.days)]
    print(f"판정기: {args.runner} · {len(bundle.days)}일 → {run_dir}")
    for c in last.cases:
        counts = " · ".join(f"{k} {v}" for k, v in c.summary.status.items() if v)
        print(f"  {c.name} {max(bundle.days)}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
