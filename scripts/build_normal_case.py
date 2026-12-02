"""정상 온보딩 비교 케이스(가명 하윤슬) → data/mock_normal/. 백로그 E1-06.

python scripts/build_normal_case.py
python -m eval.replay --mock data/mock_normal --out out/replay/normal [--drafter cached]

채다온(데이터팩 05)과 나란히 보기 위한 「막힘 없이 기한 안에 끝나는 온보딩」이다. 데이터팩 문장을 쓰지 않는다:
흔적은 rules/evidence_rules.yaml 의 증거 조건에서 바로 만들고, 엔진의 증거 매칭(recon.evidence.evaluate_rule)으로
항목마다 기한 안에 「완료」 증거가 잡히는지 확인한 뒤에만 쓴다. 그래서 이 케이스는 엔진 성능 측정이 아니라
「정상이면 화면이 이렇게 보여야 한다」는 기준선이다 (규칙에서 만든 흔적을 규칙이 찾는 것은 당연하다).

페르소나 (가명 · 합성, 실제 인물 아님)
  하윤슬 · 플랫폼 본부 콘텐츠팀 · 경력 입사 · 노트북 지급 · 리더 진소율(콘텐츠팀장) · 버디 모은결
  합격 확정 2026-09-18(금) → 입사 2026-10-05(월) → 첫 사무실 출근 2026-10-08(목). 양식 v3.1 로 시작, 11-19 v3.2
  채다온과 같은 조건(경력 · 노트북)이라 적용 항목이 같다. 다른 점:
    - 막힘 없음: 권한 누락 · 초대 메일 미수신 같은 블로커 흔적이 없다 (blocker 규칙은 만들지 않는다)
    - 모든 항목이 기한 날 오전에 끝나고, 담당자가 그날 체크박스를 체크한다 (체크 제안 · 늦음이 없어야 한다)
    - 수동 확인 항목(증거 규칙 없음)은 체크박스만 남는다 — 사람 확인이 정상 경로다
    - 개인 메시지 · 헷갈리는 다른 입사자 이벤트 없음 (distractors.jsonl 은 빈 파일)
  v3.2(11-19)에서 새로 생긴 ON-30 · ON-32 는 진행 중 입사자 소급 대상이다. 정상 흐름대로 11-20 에 끝낸다.

출력 (data/mock_normal/, 커밋하지 않음 · MockCollector 형식 docs/05 1절)
  cases.json · events.jsonl · distractors.jsonl(빈 파일) · checklist.jsonl · labels.jsonl(평가 전용, 엔진이 읽지 않음)
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from recon.deadlines import item_due  # noqa: E402
from recon.evidence import build_context, evaluate_rule  # noqa: E402
from recon.models import Case, Event  # noqa: E402

KST = timezone(timedelta(hours=9))
CUTOFF = datetime(2026, 11, 23, 18, 0, tzinfo=KST)
OUT = ROOT / "data" / "mock_normal"
RULES = ROOT / "rules" / "evidence_rules.yaml"
SOURCE = "synthetic-normal (E1-06)"

CASE = Case(
    case_id="S-01", name="하윤슬", confirmed_on=date(2026, 9, 18), start_on=date(2026, 10, 5),
    career=True, laptop=True, first_office_day=date(2026, 10, 8), leader="진소율", buddy="모은결",
    template_version="v3.2",
    template_history=[{"from": "2026-09-21", "version": "v3.1"}, {"from": "2026-11-19", "version": "v3.2"}],
    aliases=["하윤슬님"],
)
V32_ADDED = {"ON-30", "ON-32"}           # 11-19 v3.2 에서 생긴 항목 → 소급으로 11-20 에 끝낸다
V32_DONE_ON = date(2026, 11, 20)
TITLE_REGEX_SAMPLES = {                 # title_regex 를 만족하는 합성 제목 (생성 뒤 정규식으로 다시 확인한다)
    "근로계약서.*서명$": "근로계약서 {name} 서명",
    r"^\[AI 교육 [1-8]/8\]": "[AI 교육 {k}/8] 사내 AI 활용 기초",
}
LEAF_KEYS = {"channel", "kind", "title_contains", "title_prefix", "title_regex", "text_contains",
             "from", "to", "target_contains"}


def _as_list(value) -> list[str]:
    return value if isinstance(value, list) else [value]


def _fill(text: str, values: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1], m[0])), text)


def _who(name: str, ctx) -> str:
    """규칙의 역할 이름(인사 · 리더 · 버디 · 입사자 · 총무)을 사람 이름으로."""
    return _fill(ctx.roles.get(name, name), dict(ctx.values))


def _leaf_events(node: dict, ctx, owner: str, at: datetime, ref: str) -> list[dict]:
    values = dict(ctx.values)
    count = int(node.get("count_at_least", 1))
    out = []
    for k in range(1, count + 1):
        title_parts = []
        if "title_prefix" in node:
            title_parts.append(_fill(node["title_prefix"], values))
        if "title_regex" in node:
            sample = TITLE_REGEX_SAMPLES[node["title_regex"]]
            title_parts.append(_fill(sample, {**values, "k": k}))
        title_parts += [_fill(t, values) for t in node.get("title_contains", [])]
        text_parts = [_fill(t, values) for t in _as_list(node.get("text_contains", []))]
        if not text_parts and "text_not" in node:
            text_parts = ["완료"]          # text_not 은 본문이 있어야 비교된다 (None 이면 불일치)
        target_parts = [_fill(t, values) for t in _as_list(node.get("target_contains", []))]
        channel = node["channel"][0] if isinstance(node["channel"], list) else node["channel"]
        kind = node["kind"][0] if isinstance(node["kind"], list) else node["kind"]
        title = " ".join(title_parts) or None
        if "title_regex" in node and node["title_regex"].endswith("$"):
            title = TITLE_REGEX_SAMPLES[node["title_regex"]].replace("{name}", values["name"])
        target = _who(node["to"], ctx) if "to" in node else (" · ".join(target_parts) or None)
        out.append({
            "ts": (at + timedelta(minutes=10 * (k - 1))).isoformat(),
            "channel": channel, "kind": kind,
            "actor": _who(node["from"], ctx) if "from" in node else _who(owner, ctx),
            "target": target, "title": title,
            "text": " · ".join(text_parts) or None,
            "ref": f"{ref}-{k}" if count > 1 else ref, "case_hint": None, "source": SOURCE,
        })
    return out


def _node_events(node: dict, ctx, owner: str, at: datetime, ref: str) -> list[dict]:
    if "llm_signal" in node:
        return []
    if "all_of" in node:
        return [e for i, child in enumerate(node["all_of"], 1)
                for e in _node_events(child, ctx, owner, at + timedelta(minutes=i), f"{ref}.{i}")]
    if "any_of" in node:
        child = next(c for c in node["any_of"] if "llm_signal" not in c)
        return _node_events(child, ctx, owner, at, f"{ref}.1")
    if not LEAF_KEYS & node.keys():
        return []
    return _leaf_events(node, ctx, owner, at, ref)


def _done_day(rule: dict, due: date) -> date:
    if rule["id"] in V32_ADDED:
        return V32_DONE_ON
    return due


def build() -> tuple[list[dict], list[dict], list[dict], list[str]]:
    rules = yaml.safe_load(RULES.read_text(encoding="utf-8"))
    ctx = build_context(rules["roles"], CASE)
    events, checks, labels, problems = [], [], [], []
    for rule in sorted(rules["items"], key=lambda r: r["id"]):
        due = item_due(rule["condition"], rule["due"], CASE,
                       retro_due=rule.get("retro_due") if rule["id"] in V32_ADDED else None)
        if due is None:
            continue
        day = _done_day(rule, due)
        start_at = datetime.combine(max(day - timedelta(days=1), CASE.confirmed_on), time(10, 0), KST)
        done_at = datetime.combine(day, time(11, 0), KST)
        if done_at > CUTOFF:
            continue                   # 리플레이 마지막 날 뒤 기한 → 아직 하지 않은 일 (정상)
        mine = []
        for n, node in enumerate(rule.get("evidence") or [], 1):
            if node["role"] == "blocker":
                continue               # 정상 케이스: 막힘 흔적 없음
            at = start_at if node["role"] == "start" else done_at
            mine += _node_events(node, ctx, rule["owner"], at, f"norm#{rule['id']}.{n}")
        typed = [Event.model_validate(e) for e in mine]
        if rule.get("evidence") and mine:
            # done 규칙이 있으면 완료가, start 만 있으면(사람 확인 항목) 시작이 기한 안에 잡혀야 한다
            found = evaluate_rule(rule, rules["roles"], CASE, typed, CUTOFF).roles
            need = "done" if any(n["role"] == "done" for n in rule["evidence"]) else "start"
            limit = max(due, V32_DONE_ON) if rule["id"] in V32_ADDED else due
            if need not in found or found[need].ts.astimezone(KST).date() > limit:
                problems.append(f"{rule['id']}: 만든 흔적으로 기한({due}) 안 {need} 이 잡히지 않음")
        events += mine
        labels += [{"ref": e["ref"], "item_ids": [rule["id"]]} for e in mine]
        checks.append({"ts": datetime.combine(day, time(17, 0), KST).isoformat(),
                       "item_id": rule["id"], "checked": True, "source": SOURCE})
    events.sort(key=lambda e: e["ts"])
    checks.sort(key=lambda c: c["ts"])
    return events, checks, labels, problems


def _dump(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def main() -> int:
    events, checks, labels, problems = build()
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "cases.json").write_text(json.dumps([CASE.model_dump(mode="json")], ensure_ascii=False, indent=2),
                                    encoding="utf-8")
    _dump(OUT / "events.jsonl", events)
    _dump(OUT / "distractors.jsonl", [])
    _dump(OUT / "checklist.jsonl", checks)
    _dump(OUT / "labels.jsonl", labels)
    print(f"{OUT.relative_to(ROOT)}: 이벤트 {len(events)} · 체크 {len(checks)} (케이스 {CASE.name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
