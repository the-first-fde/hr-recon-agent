"""최신화 채점: 고칠 곳 · 소급 대상 · 반영 확인 (docs/05_evaluation.md 6절). 백로그: E8-08 (박정현).

python -m eval.freshness_score [--run out/replay/pipeline] [--truth data/ground_truth/freshness_truth.json]
                               [--day 2026-11-23] [--out out/freshness_score.md]

- 입력은 리플레이의 날짜별 freshness.json (recon.output.read_freshness 로 계약 검사) 과
  scripts/build_freshness_truth.py 가 만든 정답 JSON 뿐이다. 엔진 · 지식 · LLM 을 부르지 않는다.
- 채점은 한 날(기본: 실행의 마지막 날)의 freshness.json 으로 한다. 제안은 날마다 이어지므로 그날 파일에
  그때까지의 제안이 모두 있다.
- 엔진의 「확인 필요」는 맞고 틀림에 넣지 않고 「보류」로 따로 센다. 정답 자체가 「확인 필요」인 곳
  (원본이 없는 문서)에서 엔진도 「확인 필요」면 일치다.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from recon.output import ChangeProposal, FreshnessFile, read_freshness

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


def _pair_changes(proposals: list[ChangeProposal], changes: list[dict]
                  ) -> tuple[dict[int, ChangeProposal], list[ChangeProposal]]:
    """정답 양식 줄(index) ↔ 엔진 제안. 남은 제안은 짝 없음.

    기존 항목: (근거 날짜, item_id, op) 가 같으면 짝. 새 항목(add): 반영 뒤 찾은 new_item_id 가 같으면 짝,
    아직 번호가 없는 add 는 같은 근거 날짜의 남은 add 정답과 순서대로 짝짓는다 (보고에 「번호 미확정」).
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
            if p.op == "add" and _basis(p) == c["basis_date"] and p.reflection.new_item_id is None:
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
    result = Score(day=freshness.as_of.date())
    result.signals = [f"{s.signal_id} · {s.ts.date()} · {s.knowledge.doc_id + '@' + s.knowledge.version if s.knowledge else '지식 없음'}"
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
            engine += " · 번호 미확정"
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
        # 정답이 확인 필요(원본 없음)면 엔진이 고칠 곳으로 「확인 필요」를 낸 것이 맞다
        where = _where(p) if not (p is not None and t["reflection"] == UNSURE and p.judgement == UNSURE) else MATCH
        result.rows.append(Row("고칠 곳", key, where, engine, t["source"]))
        result.rows.append(Row("반영 확인", key, _reflection(p, t["reflection"]),
                               "-" if p is None else p.reflection.status, t["reflection"]))
    for p in [*unpaired, *(p for p in others if p.proposal_id not in used)]:
        result.rows.append(Row("고칠 곳", p.proposal_id, HOLD if p.judgement == UNSURE else FALSE,
                               p.judgement, NO_TRUTH))

    _score_retro(result, truth, changes, pairs, today)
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


def _rate(c: Counter, n: int) -> str:
    return f"{c[MATCH]}/{n}" + (f" ({c[MATCH] / n:.0%})" if n else "")


def render(s: Score, run: Path, truth_path: Path) -> str:
    lines = [f"# 최신화 채점 — {s.day}", "",
             f"- 입력: `{run.name}/{s.day}/freshness.json` · 정답 `{truth_path.name}`",
             "- 기준: docs/05_evaluation.md 6절. 「보류」는 엔진의 확인 필요 (맞고 틀림에 넣지 않음)", "",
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
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(s, run, truth_path), encoding="utf-8", newline="\n")
    for m in ("고칠 곳", "소급 대상", "반영 확인"):
        c = s.counts(m)
        print(f"{m}: {_rate(c, s.denominator(m))} · 보류 {c[HOLD]} · 불일치 {c[WRONG]} · 놓침 {c[MISS]} · 오탐 {c[FALSE]}")
    print(f"→ {out.relative_to(ROOT.resolve()).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
