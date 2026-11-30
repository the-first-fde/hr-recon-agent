"""E3-03: 파일·네트워크 호출 없이 증거 규칙을 결정론적으로 해석한다."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
import re
from string import Formatter
from types import MappingProxyType

from .models import Case, Event, Role

ALLOWED_CONDITION_KEYS = frozenset({
    "channel", "kind", "title_contains", "title_prefix", "title_regex", "title_not",
    "text_contains", "text_not", "from", "to", "target_contains",
})
ALLOWED_NODE_KEYS = ALLOWED_CONDITION_KEYS | frozenset({
    "role", "any_of", "all_of", "count_at_least", "after", "llm_signal",
})
_RULE_KEYS = frozenset({
    "id", "title", "owner", "with", "due", "condition", "tier", "hint", "evidence",
    "ask_if_missing", "rule_status", "content", "retro_due", "phase",
})
_LIST_KEYS = frozenset({"title_contains", "title_not", "text_contains", "text_not"})
_COMPOSITE_KEYS = ("any_of", "all_of")
_LEAF_NODE_KEYS = ALLOWED_CONDITION_KEYS | frozenset({"count_at_least", "llm_signal"})
_CONDITION_FIELDS = {"from": "actor", "to": "target", "target_contains": "target"}
_ROLES = ("start", "done", "blocker")
_PLACEHOLDERS = frozenset({"name", "leader", "buddy", "start_md"})


@dataclass(frozen=True)
class NodeMatch:
    ts: datetime
    events: tuple[Event, ...]


@dataclass(frozen=True)
class LlmCandidate:
    role: Role
    signal: str
    event: Event


@dataclass(frozen=True)
class RuleMatch:
    item_id: str
    roles: Mapping[Role, NodeMatch]
    candidates: tuple[LlmCandidate, ...]


@dataclass(frozen=True)
class MatchContext:
    values: Mapping[str, str]
    roles: Mapping[str, str]
    item_id: str = "<rule>"
    start_ts: datetime | None = None


def _error(item_id: str, key: str) -> ValueError:
    # 이벤트 본문이나 케이스 값을 오류에 넣지 않는다.
    return ValueError(f"{item_id}: invalid {key}")


def _fill(value: str, values: Mapping[str, str], item_id: str, key: str) -> str:
    try:
        for _, field, spec, conversion in Formatter().parse(value):
            if field is not None and (field not in _PLACEHOLDERS or spec or conversion):
                raise _error(item_id, key)
        return value.format_map(values)
    except (KeyError, ValueError) as exc:
        raise _error(item_id, key) from exc


def _compile_regex(pattern: str, item_id: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise _error(item_id, "title_regex") from exc


def _validate_condition_value(key: str, value: object, item_id: str) -> None:
    if key in _LIST_KEYS or (key == "kind" and isinstance(value, list)):
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise _error(item_id, key)
        strings = value
    else:
        if not isinstance(value, str):
            raise _error(item_id, key)
        strings = [value]
    placeholders = {name: "x" for name in _PLACEHOLDERS}
    for string in strings:
        filled = _fill(string, placeholders, item_id, key)
        if key == "title_regex":
            _compile_regex(filled, item_id)


def _validate_node_shape(node: dict, item_id: str) -> None:
    operators = [key for key in _COMPOSITE_KEYS if key in node]
    if len(operators) > 1:
        raise _error(item_id, " + ".join(operators))
    leaf_keys = _LEAF_NODE_KEYS.intersection(node)
    if operators and leaf_keys:
        raise _error(item_id, " + ".join(sorted(leaf_keys)))


def _validate_node(node: dict, item_id: str, top: bool = False) -> None:
    _validate_node_shape(node, item_id)
    for key in node:
        if key not in ALLOWED_NODE_KEYS:
            raise _error(item_id, str(key))
        if key in ALLOWED_CONDITION_KEYS:
            _validate_condition_value(key, node[key], item_id)
    if (top or "role" in node) and node.get("role") not in _ROLES:
        raise _error(item_id, "role")
    if "count_at_least" in node:
        count = node["count_at_least"]
        if type(count) is not int or count < 1:
            raise _error(item_id, "count_at_least")
    if "after" in node and node["after"] != "start":
        raise _error(item_id, "after")
    if "llm_signal" in node and (not isinstance(node["llm_signal"], str) or not node["llm_signal"]):
        raise _error(item_id, "llm_signal")
    for key in _COMPOSITE_KEYS:
        if key not in node:
            continue
        children = node[key]
        if not isinstance(children, list) or not children:
            raise _error(item_id, key)
        for child in children:
            if not isinstance(child, dict):
                raise _error(item_id, key)
            _validate_node(child, item_id)


def validate_rule(rule: dict) -> None:
    """항목 ID를 포함한 오류로 잘못된 키·조건 값을 거부한다."""
    if not isinstance(rule, dict):
        raise _error("<rule>", "rule")
    item_id = rule.get("id")
    if not isinstance(item_id, str) or not item_id:
        raise _error("<rule>", "id")
    for key in rule:
        if key not in _RULE_KEYS:
            raise _error(item_id, str(key))
    nodes = rule.get("evidence", [])
    if not isinstance(nodes, list):
        raise _error(item_id, "evidence")
    for node in nodes:
        if not isinstance(node, dict):
            raise _error(item_id, "evidence")
        _validate_node(node, item_id, top=True)


def build_context(roles: Mapping[str, str], case: Case) -> MatchContext:
    """허용된 케이스 필드만 사용해 독립된 치환 표를 만든다."""
    values = {"name": case.name, "leader": case.leader, "buddy": case.buddy or "",
              "start_md": f"{case.start_on.month}/{case.start_on.day}"}
    names = {**roles, "리더": case.leader, "버디": case.buddy or "", "입사자": case.name}
    return MatchContext(MappingProxyType(values), MappingProxyType(names))


def _expected(key: str, value: str, ctx: MatchContext) -> str:
    filled = _fill(value, ctx.values, ctx.item_id, key)
    if key in {"from", "to"}:
        filled = _fill(ctx.roles.get(filled, filled), ctx.values, ctx.item_id, key)
    return filled


def _validate_context_node(node: dict, ctx: MatchContext) -> None:
    """イベントが空でも、実際の置換値で正規式と役割表を検証する。"""
    for key, value in node.items():
        if key in ALLOWED_CONDITION_KEYS:
            values = value if isinstance(value, list) else [value]
            for entry in values:
                expected = _expected(key, entry, ctx)
                if key == "title_regex":
                    _compile_regex(expected, ctx.item_id)
        if key in _COMPOSITE_KEYS:
            for child in value:
                _validate_context_node(child, ctx)


def _condition_matches(key: str, value: object, event: Event, ctx: MatchContext) -> bool:
    field = _CONDITION_FIELDS.get(key, key.split("_", 1)[0])
    actual = getattr(event, field)
    if actual is None:
        return False
    if key in {"channel", "kind"}:
        choices = value if isinstance(value, list) else [value]
        return actual in [_expected(key, v, ctx) for v in choices]
    if key in _LIST_KEYS:
        expected = [_expected(key, v, ctx) for v in value]
        if key.endswith("_not"):
            return all(v not in actual for v in expected)
        return all(bool(v) and v in actual for v in expected)
    expected = _expected(key, value, ctx)
    if not expected:
        return False
    if key == "title_prefix":
        return actual.startswith(expected)
    if key == "title_regex":
        return _compile_regex(expected, ctx.item_id).search(actual) is not None
    if key == "from":
        return expected in [actor.strip() for actor in actual.split("·")]
    return expected in actual


def match_condition(cond: dict, event: Event, ctx: MatchContext) -> bool:
    """단일 조건의 모든 키를 AND로 비교한다. 참조 필드가 None이면 불일치다."""
    for key, value in cond.items():
        if key not in ALLOWED_CONDITION_KEYS:
            raise _error(ctx.item_id, str(key))
        _validate_condition_value(key, value, ctx.item_id)
    return _matches_validated_condition(cond, event, ctx)


def _matches_validated_condition(cond: dict, event: Event, ctx: MatchContext) -> bool:
    return all(_condition_matches(key, value, event, ctx) for key, value in cond.items())


def _aware(value: datetime, item_id: str, key: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise _error(item_id, key)


def _event_key(event: Event) -> tuple:
    # 동일 시각·참조에서도 입력 순서가 결과를 바꾸지 않도록 전체 값을 비교한다.
    return event.ts, event.ref, event.model_dump_json()


def _ordered(events: Sequence[Event], item_id: str) -> tuple[Event, ...]:
    for event in events:
        _aware(event.ts, item_id, "ts")
    return tuple(sorted(events, key=_event_key))


def _combine(hits: Sequence[NodeMatch | None], all_of: bool) -> NodeMatch | None:
    found = [hit for hit in hits if hit is not None]
    if not found or (all_of and len(found) != len(hits)):
        return None
    if not all_of:
        return min(found, key=lambda hit: hit.ts)
    return NodeMatch(max(hit.ts for hit in found),
                     tuple(event for hit in found for event in hit.events))


def _evaluate(node: dict, events: Sequence[Event], ctx: MatchContext,
              after: datetime | None, role: Role) -> tuple[NodeMatch | None, tuple[LlmCandidate, ...]]:
    role = node.get("role", role)
    if node.get("after") == "start":
        boundary = ctx.start_ts if ctx.start_ts is not None else after
        if boundary is None:
            return None, ()
        after = max(after, boundary) if after is not None else boundary
    conditions = {key: value for key, value in node.items() if key in ALLOWED_CONDITION_KEYS}
    pool = tuple(e for e in events if (after is None or e.ts > after)
                 and _matches_validated_condition(conditions, e, ctx))
    if "llm_signal" in node:
        return None, tuple(LlmCandidate(role, node["llm_signal"], e) for e in pool)
    for key in _COMPOSITE_KEYS:
        if key in node:
            results = [_evaluate(child, pool, ctx, after, role) for child in node[key]]
            candidates = tuple(c for _, items in results for c in items)
            return _combine([hit for hit, _ in results], key == "all_of"), candidates
    count = node.get("count_at_least", 1)
    if len(pool) < count:
        return None, ()
    return NodeMatch(pool[count - 1].ts, pool[:count]), ()


def evaluate_node(node: dict, events: Sequence[Event], ctx: MatchContext,
                  after: datetime | None = None) -> tuple[NodeMatch | None, tuple[LlmCandidate, ...]]:
    """역할은 복합 노드에서 하위 후보로 상속된다. after 경계는 엄격히 제외한다."""
    _validate_node(node, ctx.item_id)
    _validate_context_node(node, ctx)
    if after is not None:
        _aware(after, ctx.item_id, "after")
    return _evaluate(node, _ordered(events, ctx.item_id), ctx, after, node.get("role", "done"))


def _remember(found: dict[Role, NodeMatch], role: Role, hit: NodeMatch | None) -> None:
    if hit is not None and (role not in found or hit.ts < found[role].ts):
        found[role] = hit


def evaluate_rule(rule: dict, roles: Mapping[str, str], case: Case,
                  events: Sequence[Event], as_of: datetime) -> RuleMatch:
    """규칙 검증 → 미래 차단 → start 해석 → 역할별 평가. 입력을 바꾸지 않는다."""
    validate_rule(rule)
    item_id = rule["id"]
    _aware(as_of, item_id, "as_of")
    ordered = _ordered(events, item_id)
    pool = tuple(event for event in ordered if event.ts <= as_of)
    ctx = replace(build_context(roles, case), item_id=item_id)
    nodes = rule.get("evidence", [])
    for node in nodes:
        _validate_context_node(node, ctx)
    starts: dict[Role, NodeMatch] = {}
    for node in nodes:
        if node["role"] == "start":
            hit, _ = _evaluate(node, pool, ctx, None, "start")
            _remember(starts, "start", hit)
    if "start" in starts:
        ctx = replace(ctx, start_ts=starts["start"].ts)
    found: dict[Role, NodeMatch] = {}
    candidates = []
    for node in nodes:
        hit, pending = _evaluate(node, pool, ctx, None, node["role"])
        _remember(found, node["role"], hit)
        candidates.extend(pending)
    return RuleMatch(item_id, MappingProxyType(found), tuple(candidates))
