"""E8-05: 변경 신호와 검증된 초안을 기존 판정·출력 계약에 연결한다."""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from pydantic import ValidationError

from recon.context import ContextError
from recon.drafter import Drafter, DraftItem, template_rows
from recon.freshness import (
    ImpactCandidate, SignalLink, detect_signals, judge_impacts, retro_targets, unlinked_knowledge,
)
from recon.judge import KST
from recon.knowledge import KnowledgeBase, KnowledgeDoc, KnowledgeError
from recon.mapper import redact
from recon.output import (
    SCHEMA_VERSION, ChangeProposal, ChangeSignal, Decision, FreshnessFile, KnowledgeRef,
    Reflection, RetroTarget, Target, make_proposal_id, normalize_text,
)
from recon.reflection import known_decisions, reflect

TARGET_DOCS: dict[str, tuple[str, str]] = {
    "onboarding-checklist": ("온보딩 체크리스트 양식", "인사 담당자"),
}
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class _KnowledgeLink:
    """이벤트 신호를 만들지 않고 기존 초안·영향 판정 경로에 지식을 전달한다."""

    knowledge: KnowledgeDoc
    evidence_refs: tuple[str, ...]
    event: None = None
    judgement: str = "확정"


def knowledge_version(kb: KnowledgeBase, day: date) -> str:
    selected = []
    ids = sorted({doc.id for doc in kb.docs}, key=lambda id_: (id_ != "onboarding-checklist", id_))
    for id_ in ids:
        try:
            doc = kb.effective(id_, day)
        except KnowledgeError:
            continue
        selected.append(f"{doc.id} {doc.version}")
    return " · ".join(selected)


def _proposal(signal, draft, impact, template, cases, rules, kb, as_of, anchor):
    source = KnowledgeRef.of(signal.knowledge)
    title, owner = TARGET_DOCS[template.id]
    retro = []
    if draft.op == "add":
        retro = [RetroTarget(**vars(result)) for result in retro_targets(impact, cases, rules, kb, as_of)
                 if result.item_id is None]
    event_refs = (signal.event.ref,) if signal.event is not None else ()
    refs = sorted(set(signal.evidence_refs + impact.evidence_refs + event_refs + (
        f"kms:{source.doc_id}@{source.version}",)))
    return ChangeProposal(
        proposal_id=make_proposal_id(template.id, source, anchor, draft.op),
        signal_id=signal.event.ref if signal.event is not None else None, source=source,
        target=Target(doc_id=template.id, title=title, version=template.version,
                      item_id=draft.item_id, section=draft.section, owner=owner),
        op=draft.op, current=None if draft.op == "add" else template_rows(template).get(draft.item_id),
        proposed=draft.proposed, check=draft.check, evidence_refs=refs, quote=draft.quote,
        judgement=impact.judgement, reason=impact.reason, retro=retro,
        reflection=Reflection(status="남음", checked_on=None, observed_version=None,
                              observed=None, new_item_id=None, reason=None, decision=None))


def to_proposals(signal: SignalLink | _KnowledgeLink, drafts: Sequence[DraftItem], kb, cases, rules,
                 as_of: datetime) -> tuple[ChangeProposal, ...]:
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    if signal.knowledge is None or signal.judgement != "확정":
        return ()
    try:
        template = kb.effective("onboarding-checklist", as_of.astimezone(KST).date())
    except KnowledgeError:
        _LOG.warning("proposal_template_unavailable")
        return ()
    proposals, seen, new_number = [], set(), 0
    ordered = sorted(drafts, key=lambda d: (
        d.op, d.section or "", d.item_id or "",
        tuple(sorted(normalize_text(word) for word in d.check.keywords))))
    for draft in ordered:
        # 같은 항목·연산 중복은 하나만 유지한다. add는 제목/본문과 위치로 구분한다.
        key = (draft.item_id, draft.op, draft.proposed if draft.op == "add" else None,
               draft.section if draft.op == "add" else None)
        if key in seen:
            continue
        seen.add(key)
        candidate = ImpactCandidate(signal.knowledge.id, signal.knowledge.version, template.id,
                                    draft.item_id, draft.section, draft.op, "candidate", signal.evidence_refs)
        impacts = judge_impacts([candidate], kb, as_of)
        if not impacts:
            _LOG.warning("proposal_no_impact")
            continue
        if draft.op == "add":
            new_number += 1
        anchor = f"new-{new_number}" if draft.op == "add" else draft.item_id
        try:
            proposals.append(_proposal(signal, draft, impacts[0], template, cases, rules, kb, as_of, anchor))
        except ValidationError as error:
            fields = sorted({".".join(str(part) for part in entry["loc"])
                             for entry in error.errors(include_input=False)})
            _LOG.warning("proposal_contract_rejected fields=%s", fields)
        except (ValueError, TypeError):
            _LOG.warning("proposal_contract_rejected")
    return tuple(sorted(proposals, key=lambda p: p.proposal_id))


def _change_signal(link: SignalLink) -> ChangeSignal:
    event = link.event
    return ChangeSignal(
        signal_id=event.ref, channel=event.channel, kind=event.kind,
        ts=event.ts.replace(tzinfo=KST) if event.ts.utcoffset() is None else event.ts,
        title=redact(event.title) if event.title else event.title,
        actor=redact(event.actor) if event.actor else event.actor,
        knowledge=KnowledgeRef.of(link.knowledge) if link.knowledge else None,
        judgement=link.judgement, reason=link.reason)


def _new_proposals(link, kb, cases, rules, as_of, drafter):
    if link.knowledge is None or link.judgement != "확정":
        return ()
    if drafter is None:
        _LOG.warning("draft_disabled")
        return ()
    try:
        template = kb.effective("onboarding-checklist", as_of.date())
        outcome = drafter.draft(link.knowledge, template, as_of=as_of.date())
        _LOG.info("drafter model=%s prompt_version=%s attempts=%d",
                  outcome.model, outcome.prompt_version, outcome.attempts)
        if not outcome.drafts:
            _LOG.warning("draft_no_proposals")
        return to_proposals(link, outcome.drafts, kb, cases, rules, as_of)
    except (KnowledgeError, ContextError) as error:
        _LOG.warning("draft_boundary_failed exception=%s", type(error).__name__)
        return ()


def _source_key(knowledge):
    return (knowledge.doc_id, knowledge.version) if knowledge else None


def build_freshness(collector, rules, kb: KnowledgeBase, as_of: datetime, *,
                    prev: FreshnessFile | None, drafter: Drafter | None,
                    runner: str, rules_version: str,
                    decisions: Mapping[str, Decision] | None = None,
                    last_run: date | None = None) -> FreshnessFile | None:
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    as_of = as_of.astimezone(KST)
    cases = collector.cases(as_of)
    events = {}
    for case in cases:
        for event in collector.events(case, datetime.min.replace(tzinfo=KST), as_of):
            events.setdefault(event.ref, event)
    signals = {s.signal_id: s for s in prev.signals} if prev else {}
    proposals = {p.proposal_id: p for p in prev.proposals} if prev else {}
    attempted = {_source_key(s.knowledge) for s in signals.values() if s.knowledge}
    attempted.update(_source_key(p.source) for p in proposals.values())
    previous_ids = set(signals)
    links = detect_signals(tuple(events.values()), kb, as_of)
    for link in links:
        signal = _change_signal(link)
        # 전날 제안이 참조한 신호·근거 스냅샷도 함께 보존한다.
        signals.setdefault(signal.signal_id, signal)
        key = _source_key(signal.knowledge)
        if signal.signal_id in previous_ids or key in attempted:
            continue
        for proposal in _new_proposals(link, kb, cases, rules, as_of, drafter):
            proposals.setdefault(proposal.proposal_id, proposal)
        if key is not None:
            attempted.add(key)
    day = as_of.date()
    previous_day = prev.as_of.astimezone(KST).date() if prev else last_run
    since = min(previous_day + timedelta(days=1), day) if previous_day is not None else day
    for doc in unlinked_knowledge(kb, links, as_of, since=since):
        # 대상 문서의 새 판은 변경 원본이 아니라 반영 확인 대상이다.
        if doc.id in TARGET_DOCS or (doc.id, doc.version) in attempted:
            continue
        link = _KnowledgeLink(doc, (f"kms:{doc.id}@{doc.version}",))
        for proposal in _new_proposals(link, kb, cases, rules, as_of, drafter):
            proposals.setdefault(proposal.proposal_id, proposal)
    selected_decisions = known_decisions(decisions if decisions is not None else {}, proposals)
    if not signals and not proposals:
        return None
    ordered_signals = sorted(signals.values(), key=lambda s: (s.ts, s.signal_id))
    ordered_proposals = sorted(
        (reflect(p, kb, cases, rules, as_of, selected_decisions) for p in proposals.values()),
        key=lambda p: p.proposal_id)
    return FreshnessFile(
        schema_version=SCHEMA_VERSION, as_of=as_of, runner=runner, rules_version=rules_version,
        knowledge_version=knowledge_version(kb, as_of.date()), signals=ordered_signals,
        proposals=ordered_proposals, summary=FreshnessFile.summarize(ordered_signals, ordered_proposals))
