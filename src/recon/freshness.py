"""E8-03: 신호 연결·양식 차이·영향·소급 대상을 순수 함수로 판정한다."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from recon.answer_markers import DOC_ANSWER_MARKERS as ANSWER_MARKERS, has_doc_answer_marker  # noqa: F401
from recon.deadlines import applies
from recon.judge import KST
from recon.knowledge import (
    CHECKLIST_DOC_ID, KnowledgeBase, KnowledgeDoc, KnowledgeError,
    active_items, is_retroactive,
)
from recon.models import Case, Event
from recon.retriever import KIND_PRIORITY

SIGNAL_CHANNEL_KINDS = frozenset({("gmail", "received"), ("chat", "space_post")})
SIGNAL_KNOWLEDGE_KINDS = frozenset({"policy", "procedure"})
_ITEM_ROW = re.compile(r"^\| (ON-\d{2}) \|")
Judgement = Literal["확정", "확인 필요"]
Operation = Literal["add", "modify", "remove"]
RetroStatus = Literal["반영됨", "남음", "확인 필요"]


@dataclass(frozen=True)
class SignalLink:
    event: Event
    knowledge: KnowledgeDoc | None
    judgement: Judgement
    reason: str | None
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True)
class TemplateChange:
    item_id: str
    op: Operation
    old_version: str
    new_version: str
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True)
class ImpactCandidate:
    source_doc_id: str
    source_version: str
    target_doc_id: str
    item_id: str | None
    section: str | None
    op: Operation
    origin: Literal["template_diff", "candidate"]
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True)
class Impact:
    candidate: ImpactCandidate
    knowledge: KnowledgeDoc
    judgement: Judgement
    reason: str | None
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True)
class RetroJudgement:
    case_id: str
    name: str
    item_id: str | None
    due: date | None
    status: RetroStatus
    reason: str | None
    evidence_refs: tuple[str, ...]


def _day(as_of: datetime) -> date:
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    return as_of.astimezone(KST).date()


def _timestamp(event: Event) -> datetime:
    # 기존 수집기·검색기와 같이 시간대 없는 입력 이벤트는 KST로 해석한다.
    return event.ts.replace(tzinfo=KST) if event.ts.utcoffset() is None else event.ts


def _ref(doc: KnowledgeDoc) -> str:
    return f"kms:{doc.id}@{doc.version}"


def _refs(*groups: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted({ref for group in groups for ref in group if ref}))


def _effective(doc: KnowledgeDoc, day: date) -> bool:
    return doc.effective_from <= day and (doc.effective_to is None or day < doc.effective_to)


def _signal_events(events: Sequence[Event], as_of: datetime) -> tuple[Event, ...]:
    unique = {}
    for event in events:
        if (event.channel, event.kind) in SIGNAL_CHANNEL_KINDS and _timestamp(event) <= as_of:
            unique.setdefault(event.ref, event)
    return tuple(sorted(unique.values(), key=lambda e: (_timestamp(e), e.ref)))


def detect_signals(events: Sequence[Event], kb: KnowledgeBase,
                   as_of: datetime) -> tuple[SignalLink, ...]:
    """공지 채널과 지식 적용일을 연결하며 다대일·일대다 연결은 보류한다."""
    day = _day(as_of)
    versions = [doc for doc in kb.docs if doc.kind in SIGNAL_KNOWLEDGE_KINDS
                and doc.effective_from <= day]
    matches = []
    for event in _signal_events(events, as_of):
        docs = [doc for doc in versions if doc.effective_from == _timestamp(event).astimezone(KST).date()]
        if docs:
            matches.append((event, docs))
    counts = Counter(_ref(doc) for _, docs in matches for doc in docs)
    links = []
    for event, docs in matches:
        ambiguous = len(docs) > 1 or any(counts[_ref(doc)] > 1 for doc in docs)
        links.append(SignalLink(
            event, None if ambiguous else docs[0], "확인 필요" if ambiguous else "확정",
            "신호 후보 또는 연결 지식 판이 둘 이상" if ambiguous else None,
            _refs((event.ref,), tuple(_ref(doc) for doc in docs)),
        ))
    return tuple(links)


def _rows(doc: KnowledgeDoc) -> dict[str, str]:
    return {match[1]: line.rstrip("\r\n") for line in doc.body.splitlines(keepends=True)
            if (match := _ITEM_ROW.match(line))}


def unlinked_knowledge(kb: KnowledgeBase, links: Sequence[SignalLink],
                       as_of: datetime, since: date | None = None) -> tuple[KnowledgeDoc, ...]:
    """지정한 적용일 창의 공개 지식 중 확정·모호 이벤트 후보에 없는 판을 고른다."""
    day = _day(as_of)
    start = since if since is not None else day
    linked_refs = {ref for link in links for ref in link.evidence_refs}
    linked_refs.update(_ref(link.knowledge) for link in links if link.knowledge is not None)
    selected = []
    for doc in kb.docs:
        if (doc.kind not in SIGNAL_KNOWLEDGE_KINDS or doc.access_scope != "llm_allowed"
                or not start <= doc.effective_from <= day or not _effective(doc, day)
                or _ref(doc) in linked_refs):
            continue
        values = (doc.id, doc.source, str(doc.path), doc.body)
        if has_doc_answer_marker(*values):
            continue
        selected.append(doc)
    return tuple(sorted(selected, key=lambda doc: (doc.id, doc.version)))


def template_changes(kb: KnowledgeBase, as_of: datetime) -> tuple[TemplateChange, ...]:
    """현재 유효 양식과 직전 양식의 항목 집합 및 표 행 바이트를 비교한다."""
    day = _day(as_of)
    try:
        current = kb.effective(CHECKLIST_DOC_ID, day)
        previous = [doc for doc in kb.get(CHECKLIST_DOC_ID)
                    if doc.effective_from < current.effective_from]
    except (KnowledgeError, KeyError):
        return ()
    if not previous:
        return ()
    old = max(previous, key=lambda doc: doc.effective_from)
    old_items, new_items = set(old.item_ids), set(current.item_ids)
    old_rows, new_rows = _rows(old), _rows(current)
    changes = []
    for item in sorted(old_items | new_items):
        if item not in old_items:
            op = "add"
        elif item not in new_items:
            op = "remove"
        elif item in old_rows and item in new_rows and old_rows[item] != new_rows[item]:
            op = "modify"
        else:
            continue
        changes.append(TemplateChange(item, op, old.version, current.version,
                                      _refs((_ref(old), _ref(current)))))
    return tuple(changes)


def _target(candidate: ImpactCandidate) -> tuple[str, str, str, str]:
    return (candidate.target_doc_id, candidate.item_id or "", candidate.section or "", candidate.op)


def _candidate_key(candidate: ImpactCandidate) -> tuple:
    return (_target(candidate), candidate.source_doc_id, candidate.source_version,
            candidate.origin != "template_diff", candidate.evidence_refs)


def _judge_group(group: list[tuple[ImpactCandidate, KnowledgeDoc]],
                 changes: tuple[TemplateChange, ...]) -> Impact:
    ranked = sorted(group, key=lambda pair: (
        KIND_PRIORITY.index(pair[1].kind), _candidate_key(pair[0])))
    candidate, doc = ranked[0]
    # 중복 후보는 충돌이 아니다. 같은 최상위 kind의 서로 다른 근거 판만 센다.
    peers = {_ref(source) for _, source in ranked if source.kind == doc.kind}
    refs = _refs(*(c.evidence_refs + (_ref(source),) for c, source in ranked
                   if source.kind == doc.kind))
    if len(peers) > 1:
        return Impact(candidate, doc, "확인 필요", "같은 kind 충돌: 유효 근거 판이 둘 이상", refs)
    if candidate.origin == "template_diff":
        confirmed = doc.id == CHECKLIST_DOC_ID and any(
            (change.item_id, change.op, change.new_version)
            == (candidate.item_id, candidate.op, doc.version) for change in changes)
        reason = None if confirmed else "양식 판 차이와 항목 ID·op·근거 판 불일치 — 후보"
    else:
        confirmed = candidate.item_id in doc.item_ids
        reason = None if confirmed else "대상 항목 메타데이터 없음 — 후보"
    return Impact(candidate, doc, "확정" if confirmed else "확인 필요", reason, refs)


def judge_impacts(candidates: Sequence[ImpactCandidate], kb: KnowledgeBase,
                  as_of: datetime) -> tuple[Impact, ...]:
    """유효 KMS 근거를 대상별로 모아 kind 우선순위와 메타데이터로 판정한다."""
    day = _day(as_of)
    changes = template_changes(kb, as_of)
    groups = defaultdict(list)
    for candidate in sorted(candidates, key=_candidate_key):
        try:
            doc = kb.version(candidate.source_doc_id, candidate.source_version, day)
        except KnowledgeError:
            continue
        if _effective(doc, day):
            groups[_target(candidate)].append((candidate, doc))
    return tuple(_judge_group(groups[key], changes) for key in sorted(groups))


def onboarding_started(case: Case) -> date:
    """양식 첫 이력 시작일을 쓰고, 이력이 없으면 입사일로 대체한다."""
    return min((date.fromisoformat(entry["from"]) for entry in case.template_history),
               default=case.start_on)


def _retro_state(item: str | None, rule: dict | None, case: Case,
                 kb: KnowledgeBase, day: date,
                 ) -> tuple[str | None, date | None, RetroStatus, str | None]:
    if item is None:
        return None, None, "확인 필요", "반영 전 새 항목: 항목 ID 미확정"
    try:
        active = active_items(kb, case, day)
    except KnowledgeError:
        return None, None, "확인 필요", "케이스 양식 지식 판 없음 또는 이력 적용일 불일치"
    if item not in active:
        if rule is not None and rule.get("retro_due") is not None:
            due = rule["retro_due"]
            return item, date.fromisoformat(due) if isinstance(due, str) else due, "남음", None
        return None, None, "확인 필요", "케이스 활성 항목에 아직 없음"
    if rule is None:
        return item, None, "확인 필요", "규칙 없음: 적용 범위와 소급 기한 확인 필요"
    due = rule.get("retro_due")
    try:
        retroactive = is_retroactive(kb, case, item, day)
    except KnowledgeError:
        reason = "첫 양식 지식 판 없음: 소급 여부 확인 필요"
    else:
        reason = None if retroactive else "첫 양식부터 존재한 항목: 소급 여부 확인 필요"
    if reason is not None:
        if due is None:
            reason = "소급 기한 retro_due 없음"
        return item, None, "확인 필요", reason
    return item, date.fromisoformat(due) if isinstance(due, str) else due, "반영됨", None


def retro_targets(impact: Impact, cases: Sequence[Case], rules: dict,
                  kb: KnowledgeBase, as_of: datetime) -> tuple[RetroJudgement, ...]:
    """Collector가 전달한 진행 중 케이스 중 변경 전 시작한 적용 대상만 판정한다."""
    day = _day(as_of)
    if impact.candidate.op != "add" or not _effective(impact.knowledge, day):
        return ()
    item = impact.candidate.item_id
    rule = next((r for r in rules.get("items", ()) if r["id"] == item), None)
    results = []
    for case in sorted(cases, key=lambda c: (c.case_id, c.model_dump_json())):
        if onboarding_started(case) >= impact.knowledge.effective_from:
            continue
        unknown_condition = False
        try:
            if rule is not None and not applies(rule.get("condition"), case):
                continue
        except ValueError:
            unknown_condition = True
        item_id, due, status, reason = _retro_state(
            item, None if unknown_condition else rule, case, kb, day)
        if unknown_condition:
            due, status, reason = None, "확인 필요", "알 수 없는 condition: 적용 범위 확인 필요"
        refs = _refs(impact.evidence_refs, (_ref(impact.knowledge),
                     f"cases:{case.case_id}#template_history", f"cases:{case.case_id}#start_on"),
                     (f"rules/evidence_rules.yaml#{item}",) if rule is not None else ())
        results.append(RetroJudgement(case.case_id, case.name, item_id, due, status, reason, refs))
    return tuple(results)
