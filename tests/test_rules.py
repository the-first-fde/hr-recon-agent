"""rules/evidence_rules.yaml 이 양식 v3.2와 설계 문서의 숫자를 지키는지 (E2-04)."""
from collections import Counter
from pathlib import Path

import pytest
import yaml

RULES = Path(__file__).resolve().parents[1] / "rules" / "evidence_rules.yaml"
DUE_EXPRS = {
    "confirm+2", "D-14", "D-7", "D-3", "D-1", "D+0", "D+29", "D+59", "D+85", "D+86", "D+89",
    "week1_fri", "week3_fri", "first_office_day",
}


@pytest.fixture(scope="module")
def items():
    return yaml.safe_load(RULES.read_text(encoding="utf-8"))["items"]


def test_56_items_in_order(items):
    assert [i["id"] for i in items] == [f"ON-{n:02d}" for n in range(1, 57)]


def test_owner_counts_match_template(items):
    # 양식 v3.2 4절: 리더 11 · 인사 31 · 입사자 7 · 총무 6 · 버디 1
    assert Counter(i["owner"] for i in items) == {"인사": 31, "리더": 11, "입사자": 7, "총무": 6, "버디": 1}


def test_tier_counts_match_evidence_map(items):
    # docs/03_evidence_map.md: 자동 37 · 일부 8 · 사람 확인 11 (ON-38 은 DM 제외로 일부, docs/04 S4)
    assert Counter(i["tier"] for i in items) == {"auto": 37, "partial": 8, "manual": 11}


def test_due_expressions_are_known(items):
    assert {i["due"] for i in items} <= DUE_EXPRS


def test_conditions(items):
    cond = {i["id"]: i["condition"] for i in items if i["condition"]}
    assert cond == {"ON-07": "career", "ON-11": "laptop", "ON-15": "laptop", "ON-21": "laptop"}


def test_manual_items_have_ask_template(items):
    # 판단 항목(content: never, 예: ON-54)은 묻지 않고 상태만 추적한다
    missing = [i["id"] for i in items
               if i["tier"] == "manual" and not i.get("ask_if_missing") and i.get("content") != "never"]
    assert missing == [], f"manual 항목에 ask_if_missing 이 없음: {missing}"


def test_tested_rules_have_done_or_blocker_evidence(items):
    for i in items:
        if i["rule_status"] in {"draft", "tested"} and i["tier"] != "manual":
            assert i["evidence"], f"{i['id']} 는 {i['rule_status']} 인데 evidence 가 비어 있음"


def test_rule_status_values(items):
    assert {i["rule_status"] for i in items} <= {"todo", "draft", "tested"}


def test_phase_follows_template_order(items):
    # 화면 · status.json 의 phase (docs/07 4절 값). YAML 의 단계 머리글 순서와 같아야 한다
    from recon.output import Phase
    order = list(Phase.__args__)
    phases = [i["phase"] for i in items]
    assert set(phases) <= set(order)
    assert [order.index(p) for p in phases] == sorted(order.index(p) for p in phases)

def test_check_rules_rejects_unknown_condition_key():
    # #3 리뷰: 정의되지 않은 조건 키를 조용히 무시하지 않는다
    import sys
    from types import SimpleNamespace
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import check_rules as cr
    ctx = SimpleNamespace(fill=lambda x: x, who=lambda x: x)
    event = {"channel": "gmail", "kind": "sent", "title": "x"}
    assert cr.match({"channel": "gmail", "title_contains": ["x"]}, event, ctx)
    with pytest.raises(ValueError, match="정의되지 않은 조건 키"):
        cr.match({"channel": "gmail", "titel_contains": ["x"]}, event, ctx)


def test_no_rule_reads_direct_messages(items):
    # docs/04 S4 (#10): 챗 개인 메시지는 어떤 규칙도 읽지 않는다
    def kinds(node):
        if isinstance(node, dict):
            if node.get("kind"):
                yield node["kind"]
            for value in node.values():
                yield from kinds(value)
        elif isinstance(node, list):
            for value in node:
                yield from kinds(value)
    assert [i["id"] for i in items if "dm" in set(kinds(i.get("evidence", [])))] == []
