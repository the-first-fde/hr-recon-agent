"""E8-05: 변경 신호와 검증된 초안을 기존 판정·출력 계약에 연결한다."""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from recon.context import ContextError
from recon.drafter import (
    TITLE_FIELD, VERSION_SUMMARY_FIELD, Drafter, DraftItem, row_cells, template_rows,
)
from recon.freshness import (
    ITEM_METADATA_MISSING_REASON, DiffImpact, Impact, ImpactCandidate, SignalLink,
    detect_signals, judge_impacts, retro_targets,
    precommit_confirmed, template_diff_impacts, unlinked_knowledge,
)
from recon.judge import KST
from recon.knowledge import KnowledgeBase, KnowledgeDoc, KnowledgeError
from recon.mapper import redact
from recon.models import Case
from recon.output import (
    SCHEMA_VERSION, ChangeProposal, ChangeSignal, Decision, FreshnessFile, KnowledgeRef,
    Reflection, ReflectionCheck, RetroTarget, Target, make_proposal_id, normalize_text,
)
from recon.reflection import known_decisions, reflect

TARGET_DOCS: dict[str, tuple[str, str]] = {
    "onboarding-checklist": ("온보딩 체크리스트 양식", "인사 담당자"),
    "onboarding-page-template": ("온보딩 페이지 양식", "인사 담당자"),
}
_LOG = logging.getLogger(__name__)
DIFF_ADD_ANCHOR_BASE = 1000
DERIVED_DOCS_PATH = Path(__file__).resolve().parents[2] / 'rules' / 'derived_docs.yaml'
_Nonblank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
_ItemId = Annotated[str, StringConstraints(pattern=r'^ON-\d{2}$')]


class DerivedDoc(BaseModel):
    """본문 없이 체크리스트 연결 관계만 보관하는 파생 문서 메타데이터."""

    model_config = ConfigDict(extra='forbid', strict=True)
    doc_id: Annotated[str, StringConstraints(pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]*$')]
    title: _Nonblank
    owner: _Nonblank
    items: list[_ItemId] = Field(min_length=1)
    source: _Nonblank


class _DerivedDocs(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    docs: list[DerivedDoc]

    @model_validator(mode='after')
    def _unique(self):
        ids = [doc.doc_id for doc in self.docs]
        if len(ids) != len(set(ids)) or 'onboarding-checklist' in ids:
            raise ValueError('invalid derived document IDs')
        return self


def load_derived_docs(path: Path | None = None) -> tuple[DerivedDoc, ...]:
    """계보 실패는 본문이나 오류 입력을 노출하지 않고 파생 제안만 중단한다."""
    path = path if path is not None else DERIVED_DOCS_PATH
    try:
        # 상위 경로는 정규화하되 파일 자체의 심링크는 거부한다.
        if path.is_symlink() or not path.resolve().is_relative_to(path.parent.resolve()):
            raise ValueError('derived registry outside allowed directory')
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
        return tuple(_DerivedDocs.model_validate(data).docs)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError, RuntimeError):
        _LOG.warning('derived_docs_unavailable')
        return ()


def _derived_proposals(proposals, registry):
    for doc in registry:
        groups = {}
        for proposal in proposals:
            if proposal.target.doc_id != 'onboarding-checklist' or proposal.judgement != '확정':
                continue
            item = (proposal.reflection.new_item_id if proposal.op == 'add'
                    else proposal.target.item_id)
            if item in doc.items:
                groups.setdefault(_source_key(proposal.source), []).append(proposal)
        for key in sorted(groups):
            parents = groups[key]
            source = parents[0].source
            items = ' · '.join(sorted(set(doc.items)))
            current = f'체크리스트 연결 항목 {items}을 담는 파생 문서이며 원본 본문은 제공되지 않음.'
            proposed = f'체크리스트 연결 항목 {items}의 변경 사항을 확인하고 {doc.owner}가 문서 반영 여부를 확인하세요.'
            yield ChangeProposal(
                proposal_id=make_proposal_id(doc.doc_id, source, 'part-1', 'modify'),
                signal_id=None, source=source,
                target=Target(doc_id=doc.doc_id, title=doc.title, owner=doc.owner,
                              version=None, item_id=None, section='체크리스트 연결 항목'),
                op='modify', current=current, proposed=proposed,
                check=ReflectionCheck(method='text', item_id=None, expect_present=None,
                                      keywords=[], fields={}, version=None, text=proposed),
                evidence_refs=sorted({f'kms:{source.doc_id}@{source.version}',
                                      f'rules:derived_docs.yaml#{doc.doc_id}',
                                      *(p.proposal_id for p in parents)}),
                quote=None, judgement='확인 필요',
                reason=f'원본 본문이 없어 내용 대조 불가 — {doc.owner} 확인', retro=[],
                reflection=Reflection(status='남음', checked_on=None, observed_version=None,
                                      observed=None, new_item_id=None, reason=None, decision=None))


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
        impact = impacts[0]
        if (impact.reason == ITEM_METADATA_MISSING_REASON
                and precommit_confirmed(draft.op, draft.item_id, draft.quote,
                                        impact.knowledge, template)):
            impact = replace(impact, judgement='확정', reason=None)
        if draft.op == "add":
            new_number += 1
        anchor = f"new-{new_number}" if draft.op == "add" else draft.item_id
        try:
            proposals.append(_proposal(signal, draft, impact, template, cases, rules, kb, as_of, anchor))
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


def _source_key(knowledge: KnowledgeRef | None) -> tuple[str, str] | None:
    return (knowledge.doc_id, knowledge.version) if knowledge else None


def _claimed(proposal: ChangeProposal) -> tuple[str, str, str | None, str]:
    item = proposal.reflection.new_item_id if proposal.op == 'add' else proposal.target.item_id
    return (proposal.source.doc_id, proposal.source.version, item, proposal.op)


def _diff_draft(impact: DiffImpact, old: KnowledgeDoc, new: KnowledgeDoc) -> DraftItem:
    change = impact.change
    values = dict(item_id=None if change.op == 'add' else change.item_id,
                  expect_present=None, keywords=[], fields={}, version=None, text=None)
    proposed = None
    if change.op == 'modify':
        before = row_cells(old, change.item_id) or {}
        after = row_cells(new, change.item_id) or {}
        fields = {name: redact(value) for name, value in after.items()
                  if name != VERSION_SUMMARY_FIELD and value.strip() and before.get(name) != value}
        values.update(method='field_contains', fields=fields)
        proposed = '\n'.join(f'{name}: {value}' for name, value in fields.items())
    elif change.op == 'remove':
        values.update(method='item_presence', expect_present=False)
    else:
        values.update(method='new_item', keywords=[redact(word) for word in impact.keywords])
        proposed = redact((row_cells(new, change.item_id) or {}).get(TITLE_FIELD, ''))
    section = redact(impact.section) if impact.section is not None else None
    return DraftItem(item_id=values['item_id'], section=section, op=change.op,
                     proposed=proposed, check=ReflectionCheck(**values), quote=None)


def _diff_proposals(impacts: Sequence[DiffImpact], claimed: set[tuple[str, str, str | None, str]],
                    kb: KnowledgeBase, cases: Sequence[Case], rules: dict,
                    as_of: datetime) -> tuple[ChangeProposal, ...]:
    proposals = []
    for impact in impacts:
        change, source = impact.change, impact.source
        key = (source.id, source.version, change.item_id, change.op)
        if key in claimed:
            continue
        try:
            old = kb.version('onboarding-checklist', change.old_version, as_of.date())
            new = kb.version(old.id, change.new_version, as_of.date())
            draft = _diff_draft(impact, old, new)
            refs = tuple(sorted(set(change.evidence_refs + (f'kms:{source.id}@{source.version}',))))
            candidate = ImpactCandidate(source.id, source.version, old.id, draft.item_id,
                                        draft.section, change.op, 'template_diff', refs)
            linked = Impact(candidate, source, impact.judgement, impact.reason, refs)
            anchor = (f'new-{DIFF_ADD_ANCHOR_BASE + int(change.item_id.split("-")[1])}'
                      if change.op == 'add' else change.item_id)
            proposal = _proposal(_KnowledgeLink(source, refs), draft, linked, old,
                                 cases, rules, kb, as_of, anchor)
            data = proposal.model_dump()
            if proposal.current is not None:
                data['current'] = redact(proposal.current)
            proposals.append(ChangeProposal.model_validate(data))
            claimed.add(key)
        except KnowledgeError:
            _LOG.warning('template_diff_unavailable item=%s source=%s@%s',
                         change.item_id, source.id, source.version)
        except (ValidationError, ValueError):
            _LOG.warning('proposal_contract_rejected item=%s source=%s@%s',
                         change.item_id, source.id, source.version)
    return tuple(proposals)


def _reflect_derived(reflected, registry, raw_decisions, kb, cases, rules, as_of):
    for proposal in _derived_proposals(tuple(reflected.values()), registry):
        previous = reflected.get(proposal.proposal_id)
        if previous is not None:
            proposal = ChangeProposal.model_validate(proposal.model_dump() | {
                'reflection': previous.reflection,
                'evidence_refs': sorted(set(previous.evidence_refs) | set(proposal.evidence_refs))})
        derived_decisions = {proposal.proposal_id: raw_decisions[proposal.proposal_id]} \
            if proposal.proposal_id in raw_decisions else {}
        reflected[proposal.proposal_id] = reflect(
            proposal, kb, cases, rules, as_of, derived_decisions)


def build_freshness(collector, rules, kb: KnowledgeBase, as_of: datetime, *,
                    prev: FreshnessFile | None, drafter: Drafter | None,
                    runner: str, rules_version: str,
                    decisions: Mapping[str, Decision] | None = None,
                    last_run: date | None = None) -> FreshnessFile | None:
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    as_of = as_of.astimezone(KST)
    registry = load_derived_docs() if drafter is not None else ()
    target_ids = set(TARGET_DOCS) | {doc.doc_id for doc in registry}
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
        if doc.id in target_ids or (doc.id, doc.version) in attempted:
            continue
        link = _KnowledgeLink(doc, (f"kms:{doc.id}@{doc.version}",))
        for proposal in _new_proposals(link, kb, cases, rules, as_of, drafter):
            proposals.setdefault(proposal.proposal_id, proposal)
    raw_decisions = decisions if decisions is not None else {}
    ordered_signals = sorted(signals.values(), key=lambda s: (s.ts, s.signal_id))
    # Position discovery needs observation, while decisions are applied to the final ID set.
    observed = [reflect(p, kb, cases, rules, as_of, {}) for p in proposals.values()]
    if drafter is not None:
        claimed = {_claimed(p) for p in observed}
        for proposal in _diff_proposals(template_diff_impacts(kb, as_of), claimed,
                                        kb, cases, rules, as_of):
            proposals.setdefault(proposal.proposal_id, proposal)
    selected_decisions = {pid: decision for pid, decision in raw_decisions.items()
                          if pid in proposals}
    reflected = {p.proposal_id: reflect(p, kb, cases, rules, as_of, selected_decisions)
                 for p in proposals.values()}
    _reflect_derived(reflected, registry, raw_decisions, kb, cases, rules, as_of)
    known_decisions(raw_decisions, reflected)
    if not signals and not reflected:
        return None
    ordered_proposals = sorted(reflected.values(), key=lambda p: p.proposal_id)
    return FreshnessFile(
        schema_version=SCHEMA_VERSION, as_of=as_of, runner=runner, rules_version=rules_version,
        knowledge_version=knowledge_version(kb, as_of.date()), signals=ordered_signals,
        proposals=ordered_proposals, summary=FreshnessFile.summarize(ordered_signals, ordered_proposals))
