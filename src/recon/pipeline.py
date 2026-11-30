"""하루 한 번 실행하는 진입점. 백로그: E3-06 (이종은). 출력 계약: docs/07_output_contract.md.

리플레이(eval/replay.py, E5-01 박정현)와 실제 운영(예약 실행)이 같은 함수를 부른다.
①~⑥ 단계(docs/01_architecture.md 2절)는 이 함수 안에서만 엮는다.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

from recon.collectors import Collector, template_version_on
from recon.deadlines import applies, due_date
from recon.evidence import evaluate_rule
from recon.judge import KST, judge_item
from recon.knowledge import KnowledgeBase, active_items, is_retroactive
from recon.models import Case, CheckState, Event, MappingResult
from recon.output import SCHEMA_VERSION, CaseStatus, ItemStatus, StatusFile

_EVENTS_SINCE = datetime.min.replace(tzinfo=timezone(timedelta(hours=9)))

# mapper.map_message 와 같은 모양. 리플레이 · 테스트에서 가짜 매퍼로 바꿔 끼운다
Mapper = Callable[[Event, list[str], list[str]], MappingResult | None]


def run(collector: Collector, rules: dict, as_of: datetime, *,
        prev: StatusFile | None = None,
        mapper: Mapper | None = None,
        knowledge: KnowledgeBase | None = None) -> StatusFile:
    """as_of 기준으로 진행 중인 모든 케이스를 판정해 status.json 한 장을 돌려준다.

    - rules  : yaml.safe_load(rules/evidence_rules.yaml) 결과
    - prev   : 전날 결과. history · days_wrong 를 이어 쌓는 데 쓴다. None 이면 첫날
    - knowledge : 시점별 체크리스트 지식. None 이면 모든 규칙과 기존 소급 기한을 쓴다
    - mapper : None 이면 LLM 을 부르지 않는다 (등급 A · H 만으로 판정)

    파일을 쓰지 않는다. 쓰기는 부르는 쪽이 recon.output.write_json(status_path(day)) 로 한다.
    """
    if mapper is not None:
        raise NotImplementedError("mapper 연결은 E4-01 · E5-04 에서 구현")
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    if "items" not in rules or "roles" not in rules:
        raise ValueError("rules must contain items and roles")

    prev_items = {(c.case_id, i.item_id): i
                  for c in (prev.cases if prev else []) for i in c.items}
    cases = []
    for case in collector.cases(as_of):
        events = _usable_events(collector.events(case, since=_EVENTS_SINCE, until=as_of), as_of)
        checks = collector.checklist_state(case, as_of)
        cases.append(_judge_case(case, rules, events, checks, as_of, prev_items, knowledge))
    return StatusFile(
        schema_version=SCHEMA_VERSION, as_of=as_of, runner="pipeline",
        rules_version=f"evidence_rules v{rules['version']} · template {rules['template']}",
        cases=cases)


def _judge_case(case: Case, rules: dict, events: list[Event],
                checks: dict[str, CheckState], as_of: datetime,
                prev_items: dict[tuple[str, str], ItemStatus],
                knowledge: KnowledgeBase | None) -> CaseStatus:
    """당일 활성 규칙을 항목 ID 순으로 판정하고 계약의 요약을 붙인다."""
    today = as_of.astimezone(KST).date()
    active = active_items(knowledge, case, today) if knowledge is not None else None
    items = []
    for rule in sorted(rules["items"], key=lambda r: r["id"]):
        if active is not None and rule["id"] not in active:
            continue
        retroactive = (knowledge is None
                       or is_retroactive(knowledge, case, rule["id"], today))
        due = _item_due(rule, case, retroactive=retroactive)
        applicable = due is not None
        match = evaluate_rule(rule, rules["roles"], case, events, as_of) if applicable else None
        items.append(judge_item(
            rule, applies=applicable, due=due, match=match, check=checks.get(rule["id"]),
            as_of=as_of, prev=prev_items.get((case.case_id, rule["id"]))))
    return CaseStatus(
        case_id=case.case_id, name=case.name, start_on=case.start_on,
        template_version=template_version_on(case, today),
        summary=CaseStatus.summarize(items), items=items)


def _item_due(rule: dict, case: Case, *, retroactive: bool) -> date | None:
    """조건 불해당을 먼저 제외하고 소급 기한 또는 주말 보정 기한을 쓴다."""
    if not applies(rule["condition"], case):
        return None
    retro_due = rule.get("retro_due")
    if retroactive and retro_due is not None:
        return date.fromisoformat(retro_due) if isinstance(retro_due, str) else retro_due
    return due_date(rule["due"], case)


def _usable_events(events: list[Event], as_of: datetime) -> list[Event]:
    """수집기 구현과 관계없이 미래 이벤트와 개인 메시지를 이중 차단한다."""
    return [event for event in events
            if not (event.channel == "chat" and event.kind == "dm") and event.ts <= as_of]
