"""최신화 채점: 고칠 곳 · 소급 대상 · 반영 확인 (docs/05_evaluation.md 6절). 백로그: E8-08 (박정현).

python -m eval.freshness_score [--run out/replay/pipeline] [--truth data/ground_truth/freshness_truth.json]
                               [--day 2026-11-23] [--out out/freshness_score.md]

- 입력은 리플레이의 날짜별 freshness.json (recon.output.read_freshness 로 계약 검사) 과
  scripts/build_freshness_truth.py 가 만든 정답 JSON 뿐이다. 엔진 · 지식 · LLM 을 부르지 않는다.
- 채점은 한 날(기본: 실행의 마지막 날)의 freshness.json 으로 한다. 제안은 날마다 이어지므로 그날 파일에
  그때까지의 제안이 모두 있다.
- 엔진의 「확인 필요」는 맞고 틀림에 넣지 않고 「보류」로 따로 센다. 정답 자체가 「확인 필요」인 곳
  (원본이 없는 문서)에서 엔진도 「확인 필요」면 일치다.
- 실행 조건(manifest · run.json)을 보고, 전체 기간 · 마지막 날 · limits 없음이 아니면 보고서에 「기능 검증용」으로
  적는다 (run_conditions). 숫자는 그대로 계산한다.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from collections.abc import Collection
from datetime import date, datetime, timedelta
from pathlib import Path

from recon.clock import kst_date
from recon.output import ChangeProposal, FreshnessFile, Manifest, RunSummary, read_freshness, run_summary_path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TRUTH = ROOT / "data/ground_truth/freshness_truth.json"
DEFAULT_OUT = ROOT / "out/freshness_score.md"
UNSURE = "확인 필요"

# 한 칸의 결과. 일치 · 보류 · 불일치 · 놓침 · 오탐
MATCH, HOLD, WRONG, MISS, FALSE = "일치", "보류", "불일치", "놓침", "오탐"
NO_TRUTH = "정답 없음"


@dataclass(frozen=True)
class Row:
    """보고 표 한 줄. key 는 정답 쪽 이름 (없으면 엔진 제안 ID)."""
    metric: str
    key: str
    result: str
    engine: str
    truth: str


@dataclass
class Score:
    day: date
    rows: list[Row] = field(default_factory=list)
    out_of_scope: list[str] = field(default_factory=list)
    signals: list[str] = field(default_factory=list)

    def counts(self, metric: str) -> Counter:
        return Counter(r.result for r in self.rows if r.metric == metric)

    def denominator(self, metric: str) -> int:
        """정답 수. 정답에 없는 엔진 제안(오탐 · 범위 밖 보류)은 분모에 넣지 않는다."""
        return sum(1 for r in self.rows if r.metric == metric and r.truth != NO_TRUTH)


def _basis(p: ChangeProposal) -> str:
    return p.source.effective_from.isoformat()


def _content_matches(p: ChangeProposal, change: dict) -> bool:
    """번호 없는 새 항목 제안이 이 정답 줄을 말하는가: 핵심어가 모두 「변경 후」에 있다."""
    keywords = p.check.keywords if p.check.method == "new_item" else []
    after = change.get("after") or ""
    return bool(keywords) and all(k in after for k in keywords)


def _pair_changes(proposals: list[ChangeProposal], changes: list[dict]
                  ) -> tuple[dict[int, ChangeProposal], list[ChangeProposal]]:
    """정답 양식 줄(index) ↔ 엔진 제안. 남은 제안은 짝 없음.

    기존 항목: (근거 날짜, item_id, op) 가 같으면 짝. 새 항목(add): 반영 뒤 찾은 new_item_id 가 같으면 짝.
    아직 번호가 없는 add 는 내용으로 확인한다: 제안의 반영 확인 핵심어(check.keywords)가 같은 근거 날짜 add
    정답의 「변경 후」에 모두 들어 있을 때만 짝 (보고에 「번호 미확정」). 핵심어가 없거나 어느 정답과도 맞지 않으면
    짝 없음 — 순서만으로 잇지 않는다 (#83 리뷰).
    """
    pairs: dict[int, ChangeProposal] = {}
    left = list(proposals)
    for i, c in enumerate(changes):
        for p in left:
            if _basis(p) != c["basis_date"] or p.op != c["op"]:
                continue
            item = p.reflection.new_item_id if p.op == "add" else p.target.item_id
            if item == c["item_id"]:
                pairs[i] = p
                left.remove(p)
                break
    for i, c in enumerate(changes):
        if i in pairs or c["op"] != "add":
            continue
        for p in left:
            if p.op == "add" and _basis(p) == c["basis_date"] and p.reflection.new_item_id is None \
                    and _content_matches(p, c):
                pairs[i] = p
                left.remove(p)
                break
    return pairs, left


def _where(p: ChangeProposal | None) -> str:
    return MISS if p is None else (HOLD if p.judgement == UNSURE else MATCH)


def _reflection(p: ChangeProposal | None, truth: str) -> str:
    if p is None:
        return MISS
    got = p.reflection.status
    if got == truth:
        return MATCH
    return HOLD if got == UNSURE else WRONG


def score(freshness: FreshnessFile, truth: dict) -> Score:
    result = Score(day=kst_date(freshness.as_of))
    result.signals = [f"{s.signal_id} · {kst_date(s.ts)} ·{s.knowledge.doc_id + '@' + s.knowledge.version if s.knowledge else '지식 없음'}"
                      f" · {s.judgement}" for s in freshness.signals]
    changes = [c for c in truth["changes"] if c["in_scope"]]
    result.out_of_scope = [f"{c['version']} {c['item_id']} {c['op']} — {c['basis']}"
                           for c in truth["changes"] if not c["in_scope"]]
    today = result.day.isoformat()
    # 고칠 곳은 지식이 바뀐 날(근거 날짜)부터 정답이다. 반영 확인은 새 양식 판이 나온 날 전에는 남음이 정답
    changes = [c for c in changes if c["basis_date"] <= today]
    checklist = [p for p in freshness.proposals if p.target.doc_id == changes[0]["doc_id"]] if changes else []
    pairs, unpaired = _pair_changes(checklist, changes)

    for i, c in enumerate(changes):
        p = pairs.get(i)
        key = f"{c['version']} {c['item_id']} {c['op']}"
        engine = "-" if p is None else f"{p.proposal_id} · {p.judgement}"
        if p is not None and p.op == "add" and p.reflection.new_item_id is None:
            engine += " · 번호 미확정 (핵심어 일치)"
        reflected = c["reflection"] if c["date"] <= today else "남음"
        result.rows.append(Row("고칠 곳", key, _where(p), engine, c["op"]))
        result.rows.append(Row("반영 확인", key, _reflection(p, reflected),
                               "-" if p is None else p.reflection.status, reflected))

    others = [p for p in freshness.proposals if p.target.doc_id != (changes[0]["doc_id"] if changes else None)]
    used: set[str] = set()
    for t in (t for t in truth["targets"] if t["basis_date"] <= today):
        p = next((p for p in others if p.target.doc_id == t["doc_id"] and _basis(p) == t["basis_date"]
                  and p.proposal_id not in used), None)
        if p is not None:
            used.add(p.proposal_id)
        key = f"{t['version']} {t['doc_id']}"
        engine = "-" if p is None else f"{p.proposal_id} · {p.judgement}"
        # 정답이 확인 필요(원본 없음)면 엔진도 「확인 필요」를 낸 것만 맞다. 근거 없이 「확정」하면 불일치 (#83 리뷰)
        if p is not None and t["reflection"] == UNSURE:
            where = MATCH if p.judgement == UNSURE else WRONG
        else:
            where = _where(p)
        result.rows.append(Row("고칠 곳", key, where, engine, t["source"]))
        result.rows.append(Row("반영 확인", key, _reflection(p, t["reflection"]),
                               "-" if p is None else p.reflection.status, t["reflection"]))
    extra = [*unpaired, *(p for p in others if p.proposal_id not in used)]
    for p in extra:
        result.rows.append(Row("고칠 곳", p.proposal_id, HOLD if p.judgement == UNSURE else FALSE,
                               p.judgement, NO_TRUTH))

    _score_retro(result, truth, changes, pairs, today)
    # 정답과 짝이 없는 제안의 소급 대상도 센다: 확인 필요면 보류, 아니면 오탐. 분모에는 넣지 않는다 (#83 리뷰)
    for p in extra:
        for r in p.retro:
            unsure = p.judgement == UNSURE or r.status == UNSURE
            result.rows.append(Row("소급 대상", f"{p.proposal_id} · {r.name} {r.item_id or '(번호 전)'}",
                                   HOLD if unsure else FALSE, f"{r.status} · 기한 {r.due or '-'}", NO_TRUTH))
    return result


def _score_retro(result: Score, truth: dict, changes: list[dict], pairs: dict[int, ChangeProposal],
                 today: str) -> None:
    """소급 대상: (근거 날짜, 이름, 항목). 엔진 retro 의 item_id 가 비었으면 짝지은 정답 항목으로 읽는다."""
    found: dict[tuple[str, str, str], tuple[str, str]] = {}
    for i, p in pairs.items():
        for r in p.retro:
            item = r.item_id or changes[i]["item_id"]
            found[(changes[i]["basis_date"], r.name, item)] = (r.status, f"{r.status} · 기한 {r.due or '-'}")
    expected = [t for t in truth["retro"] if t["basis_date"] <= today]
    keys = {(t["basis_date"], t["name"], t["item_id"]) for t in expected}
    for t in expected:
        got = found.get((t["basis_date"], t["name"], t["item_id"]))
        res = MISS if got is None else (HOLD if got[0] == UNSURE else MATCH)
        result.rows.append(Row("소급 대상", f"{t['version']} {t['name']} {t['item_id']}", res,
                               "-" if got is None else got[1], "대상"))
    for key, (status, text) in found.items():
        if key not in keys:
            result.rows.append(Row("소급 대상", f"{key[1]} {key[2]}", HOLD if status == UNSURE else FALSE,
                                   text, NO_TRUTH))


FULL_FROM, FULL_TO = date(2026, 8, 10), date(2026, 11, 23)   # eval.replay 전체 기간과 같다 (테스트가 확인)


def run_conditions(run: Path, day: date, freshness: FreshnessFile) -> list[str]:
    """이 결과를 실제 측정값으로 써도 되는가. 못 쓰는 이유를 돌려준다 (비면 측정). 판정 결과는 바꾸지 않는다.

    docs/05 6절: 전체 기간 리플레이의 마지막 날 · 초안(drafter)을 켠 실행만 측정이다. 부분 실행 · 이전 실행의
    남은 파일 · 샘플은 기능 검증으로 표시한다 (#83 리뷰). 실행 조건은 리플레이가 남긴 run.json(#79, RunSummary)에서 읽는다."""
    return replay_conditions(run, day, freshness.as_of, freshness.runner, kind="freshness.json")


def replay_conditions(run: Path, day: date, as_of: datetime, runner: str, *, kind: str = "status.json",
                      ignore_limits: Collection[str] = ()) -> list[str]:
    """최신화 채점(run_conditions)과 상태 채점(eval.score, E5-02)이 같이 쓰는 측정 조건 검사.
    ignore_limits: 그 채점과 상관없는 run.json 제한 (상태 채점은 초안 관련 제한을 보지 않는다)."""
    reasons: list[str] = []
    if run.resolve().is_relative_to((ROOT / "docs" / "samples").resolve()):
        reasons.append("공개 샘플 (엔진 실행이 아님)")
    if kst_date(as_of) != day:
        reasons.append(f"{kind} 의 as_of({kst_date(as_of)})가 폴더 날짜와 다름")
    manifest_path, run_json = run / "manifest.json", run_summary_path(run)
    m = None
    if not manifest_path.exists():
        reasons.append("manifest.json 없음 (리플레이 실행 범위를 확인할 수 없음)")
    else:
        m = Manifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
        if (m.from_, m.to) != (FULL_FROM, FULL_TO):
            reasons.append(f"부분 기간 실행 ({m.from_} ~ {m.to})")
        if day != m.to:
            reasons.append(f"실행의 마지막 날({m.to})이 아님")
        if day not in m.dates:
            reasons.append("manifest 에 없는 날 (이전 실행이 남긴 파일)")
        if sorted(m.dates) != [m.from_ + timedelta(days=n) for n in range((m.to - m.from_).days + 1)]:
            reasons.append("manifest 날짜가 기간 전체를 덮지 않음")
        if runner != m.runner:
            reasons.append(f"판정기가 다름 ({kind.split('.')[0]} {runner} · manifest {m.runner})")
    if not run_json.exists():
        reasons.append("run.json 없음 (초안 · 매퍼 상한 등 실행 조건을 확인할 수 없음)")
    else:
        # RunSummary 계약(07 6절)으로 검증한다. 필수 필드가 빠졌으면 ValidationError → 「실행 정보를 읽지 못함」
        r = RunSummary.model_validate_json(run_json.read_text(encoding="utf-8"))
        limits = [x for x in r.limits if x not in ignore_limits]
        if limits:
            reasons.append("실행 조건 미달: " + " · ".join(limits))
        if not r.full_range:
            reasons.append("run.json: 전체 기간 실행이 아님")
        if m is not None and ((r.from_, r.to) != (m.from_, m.to) or r.runner != m.runner):
            reasons.append("run.json 과 manifest 의 기간 · 판정기가 다름 (다른 실행)")
    return reasons


def _rate(c: Counter, n: int) -> str:
    return f"{c[MATCH]}/{n}" + (f" ({c[MATCH] / n:.0%})" if n else "")


def render(s: Score, run: Path, truth_path: Path, conditions: list[str] | None = None) -> str:
    lines = [f"# 최신화 채점 — {s.day}", "",
             f"- 입력: `{run.name}/{s.day}/freshness.json` · 정답 `{truth_path.name}`",
             "- 기준: docs/05_evaluation.md 6절. 「보류」는 엔진의 확인 필요 (맞고 틀림에 넣지 않음)", ""]
    if conditions:
        lines += ["> **기능 검증용 — 실제 측정값으로 쓰지 않는다.**", ">"] + [f"> - {r}" for r in conditions] + [""]
    elif conditions is not None:
        lines += ["- 실행 조건: 전체 기간 · 마지막 날 · 실행 조건 충족 (run.json limits 없음) → 측정", ""]
    lines += [
             "| 지표 | 일치 / 정답 | 보류 | 불일치 | 놓침 | 오탐 |", "|---|---|---|---|---|---|"]
    for m in ("고칠 곳", "소급 대상", "반영 확인"):
        c = s.counts(m)
        lines.append(f"| {m} | {_rate(c, s.denominator(m))} | {c[HOLD]} | {c[WRONG]} | {c[MISS]} | {c[FALSE]} |")
    lines += ["", "## 줄별", "", "| 지표 | 정답 | 결과 | 엔진 | 정답 값 |", "|---|---|---|---|---|"]
    lines += [f"| {r.metric} | {r.key} | {r.result} | {r.engine} | {r.truth} |" for r in s.rows]
    lines += ["", "## 엔진이 잡은 변경 신호", ""] + ([f"- {x}" for x in s.signals] or ["- 없음"])
    lines += ["", "## 범위 밖 (정답 표에 있지만 지식 변경이 아님)", ""] + ([f"- {x}" for x in s.out_of_scope] or ["- 없음"])
    if not any(r.engine != "-" for r in s.rows):
        lines += ["", "> 엔진 제안이 0건이다. 수정 초안(`--drafter`)을 끈 리플레이면 측정이 아니다 (docs/05 6절)."]
    return "\n".join(lines) + "\n"


def last_day(run: Path) -> date:
    days = sorted(p.parent.name for p in run.glob("*/freshness.json"))
    if not days:
        raise FileNotFoundError("freshness.json 이 없음")
    return date.fromisoformat(days[-1])


def _inside(path: Path, *roots: Path) -> Path:
    """링크를 풀어 저장소의 허용 폴더 안인지 본다. 밖이면 ValueError (Sonar S8707, mapper_eval 과 같은 방식)."""
    resolved = path.resolve()
    if resolved.is_symlink():
        raise ValueError("unresolved_symlink")
    if not any(resolved.is_relative_to(root.resolve()) for root in roots):
        raise ValueError("path_outside_repo")
    return resolved


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="최신화 채점 → out/freshness_score.md")
    ap.add_argument("--run", type=Path, help="리플레이 출력 폴더 (out 또는 docs/samples 아래, 기본 out/replay/pipeline)")
    ap.add_argument("--truth", type=Path, help="정답 JSON (data 아래, 기본 data/ground_truth/freshness_truth.json)")
    ap.add_argument("--day", type=date.fromisoformat, help="채점할 날 (기본: 실행의 마지막 날)")
    ap.add_argument("--out", type=Path, help="보고서 (out 아래, 기본 out/freshness_score.md)")
    args = ap.parse_args(argv)
    out_root = ROOT / "out"
    try:
        run = _inside(args.run or out_root / "replay" / "pipeline", out_root, ROOT / "docs" / "samples")
        truth_path = _inside(args.truth or ROOT / "data" / "ground_truth" / DEFAULT_TRUTH.name, ROOT / "data")
        out = _inside(args.out or out_root / DEFAULT_OUT.name, out_root)
    except (OSError, ValueError):
        print("invalid_path: --run 은 out · docs/samples, --truth 는 data, --out 은 out 아래", file=sys.stderr)
        return 1
    try:
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        day = args.day or last_day(run)
        freshness = read_freshness(run / day.isoformat() / "freshness.json")
    except (OSError, ValueError, KeyError) as error:
        print(f"freshness_score_input_unavailable: {type(error).__name__} → "
              "python scripts/build_freshness_truth.py · python -m eval.replay", file=sys.stderr)
        return 1
    s = score(freshness, truth)
    try:
        conditions = run_conditions(run, day, freshness)
    except (OSError, ValueError) as error:          # manifest · run.json 이 깨졌으면 측정으로 보지 않는다
        conditions = [f"실행 정보를 읽지 못함 ({type(error).__name__})"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(s, run, truth_path, conditions), encoding="utf-8", newline="\n")
    if conditions:
        print("기능 검증용 (측정 아님): " + " / ".join(conditions))
    for m in ("고칠 곳", "소급 대상", "반영 확인"):
        c = s.counts(m)
        print(f"{m}: {_rate(c, s.denominator(m))} · 보류 {c[HOLD]} · 불일치 {c[WRONG]} · 놓침 {c[MISS]} · 오탐 {c[FALSE]}")
    print(f"→ {out.relative_to(ROOT.resolve()).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
