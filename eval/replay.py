"""리플레이 실행기. 설계: docs/05_evaluation.md · 출력 계약: docs/07_output_contract.md. 백로그: E5-01 (박정현).

python -m eval.replay                          # 엔진(recon.pipeline.run)으로 08-10 ~ 11-23 → out/replay/pipeline/
python -m eval.replay --runner baseline        # 체크박스만 믿는 기준선 → out/replay/baseline/
python -m eval.replay --from 2026-09-01 --to 2026-09-14   # 부분 기간: 개발 · 디버깅 전용 (아래)
python -m eval.replay --mapper anthropic       # 매퍼 실호출 (호출 상한 --max-calls) → 응답을 data/mock/llm_cache 에 저장
python -m eval.replay --mapper cached          # 저장한 응답만으로 다시 돌린다. 없는 응답이 있으면 멈춘다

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
import hashlib
import json
import logging
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import yaml

from eval import baseline, mapper_eval
from recon import pipeline
from recon.collectors import Collector, MockCollector
from recon.drafter import PROMPT_VERSION, CachedClient, Drafter
from recon.drafter import AnthropicDraftClient as AnthropicClient
from recon.knowledge import KnowledgeBase, KnowledgeError, load_knowledge
from recon.mapper import LlmClient, Mapper, MappingOutcome
from recon.mapper import PROMPT_VERSION as MAP_PROMPT_VERSION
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


MAPPER_MODES = ("none", "fake", "cached", "anthropic")   # --drafter(E8-05) 와 같은 이름 + 기능 검증용 fake
CACHE_PARTS = ("data", "mock", "llm_cache")             # 로컬 전용 (data/mock 은 커밋하지 않는다)


class MapperCacheMiss(RuntimeError):
    """--mapper cached 에서 저장된 응답이 없다. 원문 없이 개수만 알린다."""


@dataclass
class CachedMapClient:
    """매퍼 응답 캐시. E8-05 CachedClient 와 같은 키: sha256(model, prompt_version, system, user).

    같은 프롬프트의 응답을 **순서대로** 저장해 Mapper 재시도(잘못된 응답 → 다시 호출)까지 그대로 재현한다.
    inner 가 None 이면(cached) 저장된 응답만 쓰고, 없으면 LookupError — 실행이 끝까지 가도 결과가 달라지지 않게
    _ReplayMapper 가 MapperCacheMiss 로 멈춘다. inner 의 예외(호출 상한 등)는 저장하지 않는다."""

    inner: LlmClient | None
    cache_dir: Path
    model: str
    hits: int = 0
    misses: int = 0
    writes: int = 0
    _uses: Counter[str] = field(default_factory=Counter, init=False, repr=False)
    _missed: bool = field(default=False, init=False, repr=False)

    def take_miss(self) -> bool:
        """마지막 확인 뒤 응답이 없었는지 돌려주고 지운다 (Mapper 는 클라이언트 예외를 삼키므로 캐시가 직접 알린다)."""
        missed, self._missed = self._missed, False
        return missed

    def __post_init__(self) -> None:
        if self.cache_dir.resolve().parts[-3:] != CACHE_PARTS:
            raise ValueError("cache_dir must be data/mock/llm_cache")

    def complete(self, system: str, user: str) -> str:
        meta = {"model": self.model, "prompt_version": MAP_PROMPT_VERSION}
        payload = json.dumps([self.model, MAP_PROMPT_VERSION, system, user], ensure_ascii=False)
        key = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        path = self.cache_dir / f"map-{key}.json"
        n, self._uses[key] = self._uses[key], self._uses[key] + 1
        responses: list[str] = []
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if all(cached.get(k) == v for k, v in meta.items()) and isinstance(cached.get("responses"), list):
                responses = [r for r in cached["responses"] if isinstance(r, str)]
        except (OSError, ValueError, AttributeError):
            pass
        if n < len(responses):
            self.hits += 1
            return responses[n]
        if self.inner is None:
            self.misses += 1
            self._missed = True
            raise LookupError("mapper_cache_miss")
        response = self.inner.complete(system, user)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(meta | {"responses": [*responses[:n], response]}, ensure_ascii=False),
                        encoding="utf-8", newline="\n")
        self.writes += 1
        return response


@dataclass
class _ReplayMapper:
    """매퍼 호출 중 상한으로 차단된 이벤트 수를 추가 집계하고, cached 에서 응답이 없으면 멈춘다."""

    mapper: Mapper
    meter: mapper_eval.MeteredClient
    mode: str
    cache: CachedMapClient | None = None
    blocked_events: int = 0

    @property
    def general_affairs(self):
        return self.mapper.general_affairs

    @property
    def client(self):
        return self.mapper.client

    def map(self, event, **kwargs) -> MappingOutcome:
        outcome, blocked = self.meter.map_with_budget_status(self.mapper, event, **kwargs)
        if self.cache is not None and self.cache.take_miss():
            raise MapperCacheMiss("mapper_cache_miss")   # 조용히 「거부」로 넘기지 않고 멈춘다
        if blocked:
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


def _make_mapper(mode: str, kb: KnowledgeBase, max_calls: int, *, rules: dict | None = None,
                 cache_dir: Path | None = None) -> _ReplayMapper | None:
    """none · fake(규칙으로 답하는 가짜, 기능 검증) · cached(저장 응답만) · anthropic(실호출 + 저장).

    호출 상한은 실제 API 호출에만 센다: Mapper → 캐시 → 계측기 → Anthropic. 캐시 적중은 상한을 쓰지 않는다."""
    if max_calls < 0:
        raise ValueError("invalid_max_calls")
    if mode not in MAPPER_MODES:
        raise ValueError("invalid_mapper_mode")
    if mode == "none":
        return None
    if mode == "fake":
        signals = {rule["id"]: frozenset(
            signal for node in rule.get("evidence", ()) for signal in _rule_signals(node))
            for rule in (rules or {}).get("items", ())}
        client = mapper_eval.make_client(
            "fake", allow_live=False, signal_lookup=lambda ref, case, item: signals.get(item, frozenset()))
        meter = mapper_eval.MeteredClient(client)
        return _ReplayMapper(Mapper(meter, kb, ()), meter, mode)
    cache_dir = cache_dir or ROOT.joinpath(*CACHE_PARTS)
    if mode == "anthropic":
        meter = mapper_eval.MeteredClient(mapper_eval.make_client("live", allow_live=True), max_calls=max_calls)
        cache = CachedMapClient(meter, cache_dir, meter.model)
    else:   # 키 · SDK 없이 모델 이름만 읽는다 (AnthropicClient 는 호출할 때 SDK 를 불러온다)
        cache = CachedMapClient(None, cache_dir, mapper_eval.AnthropicClient().model)
        meter = mapper_eval.MeteredClient(cache)   # 실호출 없음. 차단 여부 집계 자리만 맞춘다
    return _ReplayMapper(Mapper(cache, kb, ()), meter, mode, cache)


def replay(collector: Collector, rules: dict, start: date, end: date, *, at: str = DEFAULT_AT,
           runner: Runner, runner_name: str, run_dir: Path, mapper=None, mapper_name: str | None = None,
           knowledge: KnowledgeBase | None = None, drafter: Drafter | None = None,
           kb: KnowledgeBase | None = None, decisions_path: Path | None = None) -> Bundle:
    """start ~ end 를 하루씩 돌려 run_dir 아래에 날짜별 status.json 과 manifest · bundle 을 쓴다."""
    hh, mm = map(int, at.split(":"))
    results: dict[date, StatusFile] = {}
    prev: StatusFile | None = None
    memo = {}
    if mapper is not None and mapper_name is None:
        # 이슈 #31: 모드까지 남긴다. 같은 모델이라도 cached(저장 응답) · anthropic(실호출)을 구분해야 한다
        mode = getattr(mapper, "mode", None)
        mapper_name = " · ".join(filter(None, (mapper.client.model, MAP_PROMPT_VERSION, mode)))
    prev_freshness = None
    if drafter is not None:
        print(f"Drafter: {drafter.client.model} · {PROMPT_VERSION}")
    for day in days(start, end):
        as_of = datetime.combine(day, time(hh, mm), tzinfo=KST)
        options = {}
        if knowledge is not None:
            options["knowledge"] = knowledge
        if runner is pipeline.run:
            options["memo"] = memo
        status = runner(collector, rules, as_of, prev=prev, mapper=mapper, **options)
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
    ap.add_argument("--mapper", choices=MAPPER_MODES, default="none",
                    help="none = 매퍼 없음 (기본) · fake = 규칙으로 답하는 가짜 (기능 검증) · "
                         "cached = data/mock/llm_cache 응답만 · anthropic = 실호출하고 응답 저장")
    ap.add_argument("--max-calls", type=int, default=20, help="anthropic 실호출 상한 (캐시 적중은 세지 않음)")
    ap.add_argument("--drafter", choices=("none", "cached", "anthropic"), default="none",
                    help="수정 초안: none(기본) · cached(로컬 캐시만) · anthropic(호출 후 캐시)")
    ap.add_argument("--knowledge", type=Path, default=ROOT / "data" / "knowledge",
                    help="지식 폴더 (pipeline 판정에는 필수, 기준선은 없으면 freshness 생략)")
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
    if args.max_calls < 0 or (args.runner != "pipeline" and args.mapper != "none"):
        print("invalid_mapper_options", file=sys.stderr)
        return 1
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
                        runner_name=args.runner, run_dir=run_dir, mapper=mapper, knowledge=kb,
                        drafter=_make_drafter(args.drafter),
                        kb=kb if kb is not None else _load_freshness_knowledge(args.knowledge),
                        decisions_path=decisions_path)
    except NotImplementedError as e:
        if args.runner == "pipeline" and str(e) == UNIMPLEMENTED:
            print("recon.pipeline.run 이 아직 구현 전입니다 (E3-06). 기준선으로 보려면: --runner baseline",
                  file=sys.stderr)
            return 2
        raise   # 엔진 안쪽의 다른 미구현은 숨기지 않는다
    except MapperCacheMiss:
        print("mapper_cache_miss: 저장된 매퍼 응답이 없습니다 → 먼저 --mapper anthropic 으로 채웁니다 "
              f"(출력 {run_dir} 는 중간까지만 쓰였습니다)", file=sys.stderr)
        return 1

    if mapper is not None:
        purpose = "기능 검증 (실제 LLM 성과 아님)" if args.mapper == "fake" else "실제 LLM 측정"
        line = f"{purpose} · calls={mapper.meter.total_calls} · blocked_events={mapper.blocked_events}"
        if mapper.cache is not None:
            line += f" · cache_hits={mapper.cache.hits} · cache_writes={mapper.cache.writes}"
        print(line)
    last = bundle.days[max(bundle.days)]
    print(f"판정기: {args.runner} · {len(bundle.days)}일 → {run_dir}")
    for c in last.cases:
        counts = " · ".join(f"{k} {v}" for k, v in c.summary.status.items() if v)
        print(f"  {c.name} {max(bundle.days)}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
