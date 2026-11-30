"""증거 규칙 점검 도구 (E2). 규칙이 리플레이 이벤트에서 무엇을 잡는지, 정답 완료일과 맞는지 본다.

python scripts/check_rules.py            # 전체
python scripts/check_rules.py ON-38      # 한 항목 자세히

- 판정 엔진(E3)이 아니다. 상태는 계산하지 않고 "증거 날짜"만 비교한다.
- llm_signal 조건은 LLM 없이 labels.jsonl 로 "완벽한 매퍼"를 흉내 낸다. 후보 중 라벨이 없는 것(오탐 위험)은 따로 보여 준다.
- tier 가 partial · manual 이면 체크박스(checklist.jsonl)를 done 증거 H 로 본다 (docs/07 7절 제안).
- E3-03 에서 이 해석기를 src/recon 으로 옮기거나 다시 짜도 된다. 조건 키 정의는 conventions/agent_authoring.md 2절.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "data" / "mock"
TRUTH = ROOT / "data" / "ground_truth" / "chae_daon_2026-11-23.csv"


def load():
    rules = yaml.safe_load((ROOT / "rules" / "evidence_rules.yaml").read_text(encoding="utf-8"))
    case = json.loads((MOCK / "cases.json").read_text(encoding="utf-8"))[0]
    rd = lambda n: [json.loads(l) for l in (MOCK / n).read_text(encoding="utf-8").splitlines() if l.strip()]
    events = rd("events.jsonl") + rd("distractors.jsonl")
    for e in events:
        e["_ts"] = datetime.fromisoformat(e["ts"])
    events.sort(key=lambda e: e["_ts"])
    labels = {l["ref"]: set(l["items"]) for l in rd("labels.jsonl")}
    checks = {c["item_id"]: datetime.fromisoformat(c["ts"]) for c in rd("checklist.jsonl")}
    truth = {r["item_id"]: r for r in csv.DictReader(TRUTH.open(encoding="utf-8"))}
    return rules, case, events, labels, checks, truth


class Ctx:
    def __init__(self, rules, case):
        s = datetime.fromisoformat(case["start_on"])
        self.vars = {"name": case["name"], "leader": case["leader"], "buddy": case.get("buddy") or "",
                     "start_md": f"{s.month}/{s.day}"}
        self.roles = {**rules.get("roles", {}), "리더": case["leader"], "버디": case.get("buddy") or "",
                      "입사자": case["name"]}

    def fill(self, s: str) -> str:
        return s.format(**self.vars)

    def who(self, s: str) -> str:
        s = self.fill(s)
        return self.roles.get(s, s)


# conventions/agent_authoring.md 2절 「조건 키」 표. 이 밖의 키는 오류로 멈춘다 (#3 리뷰: 모르는 조건을 조용히 무시하지 않기)
LEAF_KEYS = frozenset({"channel", "kind", "title_contains", "title_prefix", "title_regex", "title_not",
                       "text_contains", "text_not", "from", "to", "target_contains"})
NODE_KEYS = frozenset({"role", "any_of", "all_of", "after", "count_at_least", "llm_signal"})


def match(cond: dict, e: dict, ctx: Ctx) -> bool:
    unknown = set(cond) - LEAF_KEYS - NODE_KEYS
    if unknown:
        raise ValueError(f"정의되지 않은 조건 키: {sorted(unknown)} (conventions/agent_authoring.md 2절)")
    title, text = e.get("title") or "", e.get("text") or ""
    if "channel" in cond and e["channel"] != cond["channel"]:
        return False
    if "kind" in cond and e["kind"] not in ([cond["kind"]] if isinstance(cond["kind"], str) else cond["kind"]):
        return False
    if any(ctx.fill(x) not in title for x in cond.get("title_contains", [])):
        return False
    if "title_prefix" in cond and not title.startswith(ctx.fill(cond["title_prefix"])):
        return False
    if "title_regex" in cond and not re.search(ctx.fill(cond["title_regex"]), title):
        return False
    if any(ctx.fill(x) in title for x in cond.get("title_not", [])):
        return False
    if any(ctx.fill(x) not in text for x in cond.get("text_contains", [])):
        return False
    if any(ctx.fill(x) in text for x in cond.get("text_not", [])):
        return False
    if "from" in cond and ctx.who(cond["from"]) not in [a.strip() for a in (e.get("actor") or "").split("·")]:
        return False
    if "to" in cond and ctx.who(cond["to"]) not in (e.get("target") or ""):
        return False
    if "target_contains" in cond and ctx.fill(cond["target_contains"]) not in (e.get("target") or ""):
        return False
    return True


def satisfied(node: dict, events, ctx, item_id, labels, after=None, report=None):
    """node 가 처음 만족되는 시각과 근거 이벤트들. (None, []) 이면 미충족."""
    after = after or None
    pool = [e for e in events if after is None or e["_ts"] > after]
    if "all_of" in node:
        hits = [satisfied(n, pool, ctx, item_id, labels, None, report) for n in node["all_of"]]
        if any(t is None for t, _ in hits):
            return None, []
        return max(t for t, _ in hits), [e for _, es in hits for e in es]
    if "any_of" in node:
        hits = [h for h in (satisfied(n, pool, ctx, item_id, labels, None, report) for n in node["any_of"]) if h[0]]
        return min(hits, key=lambda h: h[0]) if hits else (None, [])
    matched = [e for e in pool if match(node, e, ctx)]
    if node.get("llm_signal"):
        accepted = [e for e in matched if item_id in labels.get(e["ref"], set())]
        if report is not None:
            report.extend(e for e in matched if e not in accepted)
        matched = accepted
    n = node.get("count_at_least", 1)
    if len(matched) < n:
        return None, []
    return matched[n - 1]["_ts"], matched[:n]


def evaluate(item, events, ctx, labels, checks):
    found, rejected = {}, []
    for ev in item.get("evidence", []):
        role = ev["role"]
        after = found.get("start", (None,))[0] if ev.get("after") == "start" else None
        if ev.get("after") == "start" and after is None:
            continue
        t, es = satisfied(ev, events, ctx, item["id"], labels, after, rejected)
        if t and (role not in found or t < found[role][0]):
            found[role] = (t, es)
    if item["tier"] in ("partial", "manual") and "done" not in found and item["id"] in checks:
        found["done"] = (checks[item["id"]], [{"ref": "checklist", "channel": "checklist", "title": "체크박스(H)"}])
    return found, rejected


def main(argv: list[str]) -> int:
    if not (MOCK / "events.jsonl").exists() or not TRUTH.exists():
        print("먼저 scripts/build_ground_truth.py · scripts/build_mock_events.py 를 실행하세요", file=sys.stderr)
        return 1
    rules, case, events, labels, checks, truth = load()
    ctx = Ctx(rules, case)
    only = set(argv)
    bad = 0
    print(f"{'ID':<6}{'tier':<8}{'정답':<12}{'규칙 done':<12}{'start':<12}결과")
    for item in rules["items"]:
        if only and item["id"] not in only:
            continue
        found, rejected = evaluate(item, events, ctx, labels, checks)
        gt = truth[item["id"]]
        expect = gt["completed_on"] or "-"
        done = found.get("done", (None,))[0]
        start = found.get("start", (None,))[0]
        got = done.date().isoformat() if done else "-"
        ok = got == expect
        h = " (H)" if done and found["done"][1][0].get("ref") == "checklist" else ""
        mark = "OK" if ok else ("DIFF" + (" ← 관측 불가, 체크일로 대체" if h else ""))
        if not ok and item["tier"] == "auto":
            bad += 1
        print(f"{item['id']:<6}{item['tier']:<8}{expect:<12}{got + h:<12}{(start.date().isoformat() if start else '-'):<12}{mark}"
              + (f"  ⚠ LLM이 걸러야 할 후보 {len(rejected)}" if rejected else ""))
        if only:
            for role, (t, es) in found.items():
                for e in es:
                    print(f"    {role:<7} {e.get('ts', '')[:16]:<17} {e.get('channel'):<9} {e.get('title') or e.get('text')}  [{e.get('ref')}]")
            for e in rejected:
                print(f"    reject  {e['ts'][:16]:<17} {e['channel']:<9} {e.get('title') or e.get('text')}  [{e['ref']}]")
    print(f"\n자동 확인 항목 불일치: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
