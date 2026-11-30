"""E3-03: 합성 규칙과 합성 이벤트로 증거 해석 계약을 검증한다."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from itertools import permutations
from pathlib import Path
import ast

import pytest
import yaml

from recon.evidence import (
    ALLOWED_CONDITION_KEYS, ALLOWED_NODE_KEYS, LlmCandidate, NodeMatch,
    build_context, evaluate_node, evaluate_rule, match_condition, validate_rule,
)
from recon.models import Case, Event

KST = timezone(timedelta(hours=9))
BASE = datetime(2026, 1, 5, 9, tzinfo=KST)


@pytest.fixture
def case():
    return Case(case_id="synthetic-case", name="가상입사자", leader="가상리더",
                buddy="가상버디", confirmed_on="2026-01-01", start_on="2026-01-05",
                first_office_day="2026-01-05", career=True, laptop=True)


def event(hour=0, **values):
    return Event(**{"ts": BASE + timedelta(hours=hour), "channel": "gmail",
                    "kind": "sent", "ref": f"synthetic-{hour}", **values})


def rule(*nodes):
    return {"id": "ON-TEST", "evidence": list(nodes)}


def run(case, nodes, events, as_of=None):
    return evaluate_rule(rule(*nodes), {"총무": "가상총무", "인사": "가상인사"},
                         case, events, as_of or BASE + timedelta(days=1))


@pytest.mark.parametrize("condition,values", [
    ({"channel": "chat"}, {"channel": "chat", "kind": "dm"}),
    ({"kind": "received"}, {"kind": "received"}),
    ({"kind": ["received", "sent"]}, {"kind": "received"}),
    ({"title_contains": ["안내", "계정"]}, {"title": "계정 생성 안내"}),
    ({"title_prefix": "[안내]"}, {"title": "[안내] 합류"}),
    ({"title_regex": r"^안내 \d+$"}, {"title": "안내 12"}),
    ({"title_not": ["취소", "예정"]}, {"title": "완료 안내"}),
    ({"text_contains": ["처리", "완료"]}, {"text": "처리 모두 완료"}),
    ({"text_not": ["처리 전", "취소"]}, {"text": "처리 완료"}),
    ({"from": "총무"}, {"actor": "다른가상인 · 가상총무 "}),
    ({"to": "인사"}, {"target": "가상인사 담당"}),
    ({"target_contains": "온보딩"}, {"target": "온보딩 스페이스"}),
])
def test_each_condition_matches(case, condition, values):
    assert match_condition(condition, event(**values),
                           build_context({"총무": "가상총무", "인사": "가상인사"}, case))


@pytest.mark.parametrize("condition,values", [
    ({"channel": "chat"}, {}),
    ({"kind": "received"}, {}),
    ({"kind": ["received", "dm"]}, {}),
    ({"title_contains": ["계정", "안내"]}, {"title": "계정"}),
    ({"title_prefix": "안내"}, {"title": "새 안내"}),
    ({"title_regex": "^안내$"}, {"title": "새 안내"}),
    ({"title_not": ["취소"]}, {"title": "일정 취소"}),
    ({"text_contains": ["처리", "완료"]}, {"text": "처리 중"}),
    ({"text_not": ["처리 전"]}, {"text": "현재 처리 전"}),
    ({"from": "총무"}, {"actor": "가상총무보조"}),
    ({"to": "인사"}, {"target": "가상리더"}),
    ({"target_contains": "온보딩"}, {"target": "일반"}),
])
def test_each_condition_rejects(case, condition, values):
    assert not match_condition(condition, event(**values),
                               build_context({"총무": "가상총무", "인사": "가상인사"}, case))


def test_conditions_are_and(case):
    nodes = [{"role": "done", "channel": "gmail", "kind": "sent",
              "title_contains": ["안내", "계정"]}]
    events = [event(0, title="계정"), event(1, title="계정 안내", channel="chat", kind="dm"),
              event(2, title="계정 안내"), event(1, title="계정 안내", kind="received")]
    assert run(case, nodes, events).roles["done"] == NodeMatch(events[2].ts, (events[2],))


@pytest.mark.parametrize("key", ["title_contains", "text_contains", "from", "to", "target_contains"])
def test_missing_event_fields_do_not_match(case, key):
    value = ["가상"] if key.endswith("contains") and key != "target_contains" else "가상"
    assert not match_condition({key: value}, event(), build_context({}, case))


def test_placeholders_and_case_roles(case):
    ctx = build_context({"리더": "덮어쓰면안됨"}, case)
    cond = {"title_prefix": "{name} / {leader} / {buddy} / {start_md}",
            "from": "리더", "to": "입사자"}
    assert match_condition(cond, event(title="가상입사자 / 가상리더 / 가상버디 / 1/5 안내",
                                      actor="가상리더", target="가상입사자"), ctx)
    assert match_condition({"from": "버디"}, event(actor="가상버디"), ctx)
    assert match_condition({"from": "{name}"}, event(actor="가상입사자"), ctx)


def test_absent_buddy_is_not_an_actor(case):
    case.buddy = None
    ctx = build_context({}, case)
    assert not match_condition({"from": "버디"}, event(), ctx)
    assert not match_condition({"to": "{buddy}"}, event(target="다른가상인"), ctx)


def test_any_all_nested_and_missing(case):
    events = [event(0, title="A"), event(2, title="B"), event(4, title="C")]
    a, b, c = ({"title_contains": [value]} for value in "ABC")
    nodes = [{"role": "done", "any_of": [c, {"all_of": [a, b]}]}]
    assert run(case, nodes, events).roles["done"] == NodeMatch(events[1].ts, tuple(events[:2]))
    assert run(case, [{"role": "done", "all_of": [a, c]}], events[:2]).roles == {}
    assert run(case, [{"role": "done", "any_of": [c]}], events[:2]).roles == {}


@pytest.mark.parametrize("size", [1, 2, 3])
def test_count_uses_nth_event(case, size):
    events = [event(i) for i in range(size)]
    result = run(case, [{"role": "done", "kind": "sent", "count_at_least": 2}], events)
    if size < 2:
        assert result.roles == {}
    else:
        assert result.roles["done"] == NodeMatch(events[1].ts, tuple(events[:2]))


@pytest.mark.parametrize("nested", [False, True])
def test_after_start_is_strict_and_uses_earliest_start(case, nested):
    done = {"kind": "received", "after": "start"}
    nodes = [{"role": "done", **({"any_of": [done]} if nested else done)},
             {"role": "start", "title_contains": ["later"]},
             {"role": "start", "kind": "sent"}]
    events = [event(-1, kind="received"), event(0), event(0, kind="received"),
              event(1, kind="received"), event(2, title="later")]
    result = run(case, nodes, events)
    assert result.roles["start"].ts == BASE
    assert result.roles["done"].events == (events[3],)
    assert run(case, nodes, [events[0], events[2], events[3]]).roles == {}


def test_after_parameter_on_public_node(case):
    events = [event(0), event(1)]
    hit, candidates = evaluate_node({"role": "done", "kind": "sent"}, events,
                                    build_context({}, case), BASE)
    assert hit == NodeMatch(events[1].ts, (events[1],))
    assert candidates == ()


def test_public_node_can_receive_resolved_start_boundary(case):
    events = [event(0), event(1)]
    hit, candidates = evaluate_node({"role": "done", "after": "start"}, events,
                                    build_context({}, case), BASE)
    assert hit == NodeMatch(events[1].ts, (events[1],))
    assert candidates == ()


def test_missing_item_id_is_a_validation_error():
    with pytest.raises(ValueError, match="id"):
        validate_rule({"evidence": []})


def test_context_regex_is_validated_without_events(case):
    case.name = "가상("
    with pytest.raises(ValueError, match="ON-TEST.*title_regex"):
        run(case, [{"role": "done", "title_regex": "^{name}$"}], [])


def test_as_of_includes_boundary_but_not_future(case):
    boundary = event()
    future = event(ts=BASE + timedelta(seconds=1), ref="future")
    assert run(case, [{"role": "done", "count_at_least": 2}], [boundary, future], BASE).roles == {}
    assert run(case, [{"role": "done"}], [future, boundary], BASE).roles["done"].events == (boundary,)


@pytest.mark.parametrize("naive_part", ["as_of", "event", "node_after"])
def test_naive_datetimes_raise(case, naive_part):
    naive = BASE.replace(tzinfo=None)
    with pytest.raises(ValueError):
        if naive_part == "node_after":
            evaluate_node({"role": "done"}, [event()], build_context({}, case), naive)
        else:
            run(case, [{"role": "done"}],
                [event(ts=naive if naive_part == "event" else BASE)],
                naive if naive_part == "as_of" else BASE)


def test_candidates_never_become_evidence_and_inherit_role(case):
    events = [event(0, kind="sent"), event(1, channel="chat", kind="dm"),
              event(2, channel="chat", kind="dm")]
    nodes = [{"role": "start", "kind": "sent"},
             {"role": "blocker", "after": "start", "any_of": [
                 {"kind": "dm", "llm_signal": "blocker"}]}]
    result = run(case, nodes, events)
    assert set(result.roles) == {"start"}
    assert result.candidates == tuple(LlmCandidate("blocker", "blocker", e) for e in events[1:])
    assert run(case, nodes, events[1:]).candidates == ()


def test_all_of_with_llm_branch_cannot_complete(case):
    result = run(case, [{"role": "done", "all_of": [
        {"kind": "sent"}, {"kind": "dm", "llm_signal": "done"}]}],
        [event(0), event(1, channel="chat", kind="dm")])
    assert result.roles == {}
    assert len(result.candidates) == 1


@pytest.mark.parametrize("nodes,events", [([], [event()]), ([{"role": "done"}], []),
                                         ([{"role": "done", "kind": "missing"}], [event()])])
def test_empty_results(case, nodes, events):
    result = run(case, nodes, events)
    assert result.item_id == "ON-TEST"
    assert result.roles == {}
    assert result.candidates == ()


def test_same_role_earliest_and_input_permutations(case):
    nodes = [{"role": "done", "kind": "received"}, {"role": "done", "kind": "sent"},
             {"role": "blocker", "llm_signal": "blocker", "kind": "dm"}]
    events = [event(2, kind="received"), event(0), event(1, channel="chat", kind="dm"),
              event(0, ref="synthetic-tie", title="tie")]
    inputs = (rule(*nodes), {"総務": "仮名"}, case, events)
    before = deepcopy(inputs)
    expected = evaluate_rule(*inputs, BASE + timedelta(days=1))
    for shuffled in permutations(events):
        assert evaluate_rule(inputs[0], inputs[1], case, shuffled,
                             BASE + timedelta(days=1)) == expected
    assert expected.roles["done"].ts == BASE
    assert inputs == before


@pytest.mark.parametrize("node,key", [
    ({"unknown": True}, "unknown"),
    ({"title_contains": ["{unknown}"]}, "title_contains"),
    ({"title_prefix": "{name.__class__}"}, "title_prefix"),
    ({"title_prefix": "{"}, "title_prefix"),
    ({"title_regex": "["}, "title_regex"),
    ({"title_contains": "word"}, "title_contains"),
    ({"text_not": [1]}, "text_not"),
    ({"kind": 1}, "kind"),
    ({"channel": ["gmail"]}, "channel"),
    ({"count_at_least": 0}, "count_at_least"),
    ({"count_at_least": -1}, "count_at_least"),
    ({"count_at_least": True}, "count_at_least"),
    ({"count_at_least": 1.5}, "count_at_least"),
    ({"after": "done"}, "after"),
    ({"role": "finish"}, "role"),
    ({"any_of": {}}, "any_of"),
    ({"all_of": []}, "all_of"),
    ({"any_of": [None]}, "any_of"),
    ({"llm_signal": 7}, "llm_signal"),
])
def test_invalid_node_reports_item_and_key_even_without_events(case, node, key):
    invalid = rule({"role": "done", **node})
    for check in (validate_rule, lambda r: evaluate_rule(r, {}, case, [], BASE)):
        with pytest.raises(ValueError) as exc:
            check(invalid)
        assert "ON-TEST" in str(exc.value)
        assert key in str(exc.value)


@pytest.mark.parametrize("invalid,key", [
    ({"id": "ON-TEST", "unknown": 1}, "unknown"),
    ({"id": "ON-TEST", "evidence": {}}, "evidence"),
    ({"id": "ON-TEST", "evidence": [None]}, "evidence"),
    ({"id": "ON-TEST", "evidence": [{}]}, "role"),
    ({"id": "ON-TEST", "evidence": [{"role": "done", "any_of": [{"oops": 1}]}]}, "oops"),
])
def test_invalid_rule_shape(invalid, key):
    with pytest.raises(ValueError) as exc:
        validate_rule(invalid)
    assert "ON-TEST" in str(exc.value) and key in str(exc.value)


def assert_invalid_combination(case, node, *keys):
    checks = [lambda: validate_rule(rule(node)),
              lambda: run(case, [node], []),
              lambda: run(case, [node], [event(title="안내", text="완료")]),
              lambda: evaluate_node(node, [], build_context({}, case))]
    for index, check in enumerate(checks):
        with pytest.raises(ValueError) as exc:
            check()
        message = str(exc.value)
        assert all(key in message for key in keys)
        if index < 3:
            assert "ON-TEST" in message


@pytest.mark.parametrize("operator", ["any_of", "all_of"])
@pytest.mark.parametrize("nested", [False, True])
def test_review_composite_count_is_rejected(case, operator, nested):
    invalid = {operator: [{"kind": "sent"}], "count_at_least": 2}
    node = {"role": "done", **({"any_of": [invalid]} if nested else invalid)}
    assert_invalid_combination(case, node, "count_at_least")


@pytest.mark.parametrize("operator", ["any_of", "all_of"])
def test_review_count_on_leaf_inside_composite_remains_valid(case, operator):
    events = [event(0), event(1), event(3, kind="received")]
    node = {"role": "done", operator: [
        {"kind": "sent", "count_at_least": 2}, {"kind": "received"}]}
    hit = run(case, [node], events).roles["done"]
    expected_events = events if operator == "all_of" else events[:2]
    assert hit == NodeMatch(expected_events[-1].ts, tuple(expected_events))


@pytest.mark.parametrize("nested", [False, True])
def test_review_both_composite_operators_are_rejected(case, nested):
    invalid = {"all_of": [{"kind": "sent"}], "any_of": [{"kind": "missing"}]}
    node = {"role": "done", **({"all_of": [invalid]} if nested else invalid)}
    assert_invalid_combination(case, node, "all_of", "any_of")


@pytest.mark.parametrize("operator", ["any_of", "all_of"])
@pytest.mark.parametrize("leaf", [
    {"channel": "gmail"}, {"kind": "sent"}, {"title_contains": ["안내"]},
    {"title_prefix": "안내"}, {"title_regex": ".*"}, {"title_not": ["취소"]},
    {"text_contains": ["완료"]}, {"text_not": ["취소"]}, {"from": "가상인"},
    {"to": "가상인"}, {"target_contains": "온보딩"}, {"llm_signal": "done"},
])
def test_review_composite_leaf_conditions_are_rejected(case, operator, leaf):
    node = {"role": "done", operator: [{"kind": "sent"}], **leaf}
    assert_invalid_combination(case, node, *leaf)


@pytest.mark.parametrize("condition,field", [
    ({"title_not": ["취소"]}, "title"), ({"text_not": ["취소"]}, "text"),
    ({"title_regex": ".*"}, "title"), ({"title_regex": "^$"}, "title"),
    ({"title_not": []}, "title"), ({"text_not": []}, "text"),
    ({"title_contains": []}, "title"), ({"text_contains": []}, "text"),
    ({"title_prefix": "안내"}, "title"), ({"from": "가상인"}, "actor"),
    ({"to": "가상인"}, "target"), ({"target_contains": "온보딩"}, "target"),
])
def test_review_none_field_never_matches_or_creates_candidates(case, condition, field):
    missing = event(title="안내", text="완료", actor="가상인", target="가상인 온보딩")
    missing = missing.model_copy(update={field: None})
    assert not match_condition(condition, missing, build_context({}, case))
    assert run(case, [{"role": "done", **condition}], [missing]).roles == {}
    candidate = run(case, [{"role": "done", "llm_signal": "done", **condition}], [missing])
    assert candidate.roles == {} and candidate.candidates == ()


@pytest.mark.parametrize("condition,field", [
    ({"title_not": ["취소"]}, "title"), ({"text_not": ["취소"]}, "text"),
    ({"title_regex": "^$"}, "title"),
])
def test_review_explicit_empty_string_keeps_condition_semantics(case, condition, field):
    empty = event(**{field: ""})
    assert match_condition(condition, empty, build_context({}, case))
    assert run(case, [{"role": "done", **condition}], [empty]).roles["done"].events == (empty,)


def test_allowed_key_constants():
    assert isinstance(ALLOWED_CONDITION_KEYS, frozenset)
    assert isinstance(ALLOWED_NODE_KEYS, frozenset)
    assert ALLOWED_CONDITION_KEYS == frozenset({"channel", "kind", "title_contains", "title_prefix",
        "title_regex", "title_not", "text_contains", "text_not", "from", "to", "target_contains"})
    assert ALLOWED_CONDITION_KEYS <= ALLOWED_NODE_KEYS


def test_phase_is_item_metadata_only(case):
    original = rule({"role": "done", "kind": "sent"})
    events = [event()]
    expected = evaluate_rule(original, {}, case, events, BASE)
    with_phase = {**original, "phase": "합성 단계"}
    validate_rule(with_phase)
    assert evaluate_rule(with_phase, {}, case, events, BASE) == expected
    assert evaluate_rule(with_phase, {}, case, [], BASE).roles == {}
    assert "phase" not in ALLOWED_NODE_KEYS
    with pytest.raises(ValueError, match="ON-TEST.*phase"):
        validate_rule(rule({"role": "done", "phase": "합성 단계"}))
    with pytest.raises(ValueError, match="phase"):
        match_condition({"phase": "합성 단계"}, events[0], build_context({}, case))


def test_runtime_has_no_io_or_mapper_imports():
    path = Path(__file__).resolve().parents[1] / "src/recon/evidence.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    allowed = {"__future__", "collections.abc", "dataclasses", "datetime", "re", "string", "types", "typing", "models"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name in allowed for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.module in allowed
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"open", "eval", "exec", "__import__"}


def test_pr3_yaml_rules_when_roles_present():
    path = Path(__file__).resolve().parents[1] / "rules/evidence_rules.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if "roles" not in document:
        pytest.skip("PR #3 머지 전: 맨 위 roles가 없는 main YAML은 해석 대상에서 제외")
    assert len(document["items"]) == 56
    for item in document["items"]:
        validate_rule(item)
