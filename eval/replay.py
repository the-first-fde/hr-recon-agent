"""리플레이 실행기. 설계: docs/05_evaluation.md · 출력 계약: docs/07_output_contract.md. 백로그: E5-01 (박정현).

python -m eval.replay                                      # 08-10 ~ 11-23, 매일 18:00, 판정기 자동 선택
python -m eval.replay --from 2026-09-01 --to 2026-09-14    # 기간 줄여서
python -m eval.replay --runner baseline                    # 체크박스만 믿는 기준선으로 (eval/baseline.py)

→ out/replay/{YYYY-MM-DD}/status.json · out/replay/manifest.json · out/replay/bundle.json

하루마다: 전날 결과(prev) → 판정기(collector, rules, as_of, prev=…) → status.json.
판정기는 recon.pipeline.run (E3-06, 이종은) 이 기본이고, 아직 구현 전이면 eval.baseline.run 으로 대신한다.
리플레이는 판정하지 않는다. 부르고 · 이어 붙이고 · 쓰기만 한다.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import yaml

from eval import baseline
from recon import pipeline
from recon.collectors import Collector, MockCollector
from recon.output import SCHEMA_VERSION, Bundle, Manifest, ManifestCase, StatusFile, status_path, write_json

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "rules" / "evidence_rules.yaml"
DEFAULT_FROM, DEFAULT_TO, DEFAULT_AT = date(2026, 8, 10), date(2026, 11, 23), "18:00"

Runner = Callable[..., StatusFile]


def days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def pick_runner(name: str, collector: Collector, rules: dict, as_of: datetime) -> tuple[str, Runner]:
    """auto: pipeline.run 을 한 번 불러 보고, 구현 전(NotImplementedError)이면 기준선으로."""
    if name == "baseline":
        return "baseline", baseline.run
    if name == "pipeline":
        return "pipeline", pipeline.run
    try:
        pipeline.run(collector, rules, as_of)
        return "pipeline", pipeline.run
    except NotImplementedError:
        return "baseline", baseline.run


def replay(collector: Collector, rules: dict, start: date, end: date, *, at: str = DEFAULT_AT,
           runner: Runner, out_dir: Path = ROOT / "out") -> Bundle:
    """start ~ end 를 하루씩 돌려 날짜별 status.json 과 manifest · bundle 을 쓴다."""
    hh, mm = map(int, at.split(":"))
    results: dict[date, StatusFile] = {}
    prev: StatusFile | None = None
    for day in days(start, end):
        as_of = datetime.combine(day, time(hh, mm), tzinfo=KST)
        status = runner(collector, rules, as_of, prev=prev)
        write_json(status, status_path(day, out_dir))
        results[day] = status
        prev = status

    seen: dict[str, str] = {}
    for status in results.values():
        for c in status.cases:
            seen.setdefault(c.case_id, c.name)
    manifest = Manifest(
        schema_version=SCHEMA_VERSION, generated_at=datetime.now(KST), from_=start, to=end, at=at,
        cases=[ManifestCase(case_id=k, name=v) for k, v in seen.items()], dates=list(results),
        rules_version=baseline.rules_version(rules))
    bundle = Bundle(manifest=manifest, days=results)
    write_json(manifest, out_dir / "replay" / "manifest.json")
    write_json(bundle, out_dir / "replay" / "bundle.json")
    return bundle


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="채다온 리플레이 → out/replay/")
    ap.add_argument("--from", dest="start", type=date.fromisoformat, default=DEFAULT_FROM)
    ap.add_argument("--to", dest="end", type=date.fromisoformat, default=DEFAULT_TO)
    ap.add_argument("--at", default=DEFAULT_AT, help="매일 실행 시각 HH:MM (KST)")
    ap.add_argument("--runner", choices=["auto", "pipeline", "baseline"], default="auto")
    args = ap.parse_args(argv)

    mock = ROOT / "data" / "mock"
    if not (mock / "cases.json").exists():
        print("data/mock 이 없습니다 → python scripts/build_mock_events.py", file=sys.stderr)
        return 1
    if args.end < args.start:
        print("--to 가 --from 보다 앞입니다", file=sys.stderr)
        return 1

    collector = MockCollector(mock)
    rules = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
    first = datetime.combine(args.start, time(*map(int, args.at.split(":"))), tzinfo=KST)
    name, runner = pick_runner(args.runner, collector, rules, first)
    if name == "baseline":
        print("판정기: 기준선 (체크박스만 믿음) — pipeline.run 구현 전이거나 --runner baseline")
    else:
        print("판정기: recon.pipeline.run")

    bundle = replay(collector, rules, args.start, args.end, at=args.at, runner=runner)
    last = bundle.days[max(bundle.days)]
    print(f"{len(bundle.days)}일 → out/replay/ (날짜별 status.json · manifest.json · bundle.json)")
    for c in last.cases:
        counts = " · ".join(f"{k} {v}" for k, v in c.summary.status.items() if v)
        print(f"  {c.name} {max(bundle.days)}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
