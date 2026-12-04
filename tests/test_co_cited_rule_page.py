"""E8-30-07: 합성 문서로 함께 안내된 규정 제안의 경계를 검증한다."""
import unicodedata
from datetime import date
from types import SimpleNamespace

import pytest

from recon import proposals as module
from recon.drafter import build_draft_context
from recon.freshness import detect_signals, template_diff_impacts, unlinked_knowledge
from recon.knowledge import KnowledgeBase
from recon.notion_normalize import NotionReadError, NotionProperties, validate_properties
from recon.output import ChangeProposal, FreshnessFile
from recon.reflection import reflect
from test_derived_docs import EmptyCollector, checklist, snapshot
from test_reflection import document, instant

SOURCE_TITLE = 'Synthetic source guidance revision'
RULE_TITLE = 'Synthetic companion manual'
HEADER = '| ID | 항목 | 담당 | 비고 | 안내 문서 |\n| --- | --- | --- | --- | --- |\n'


def doc(id_, version, start, end=None, **updates):
    base = document(version, start, end, 'Synthetic content', (), id_)
    return base.model_copy(update=dict(title=RULE_TITLE if id_ == 'companion' else SOURCE_TITLE,
                                      kind='rule' if id_ == 'companion' else 'policy',
                                      access_scope='llm_allowed') | updates)


def fixture(*, tokens=None, op='modify', extra=(), rule_updates=None):
    tokens = tokens if tokens is not None else f'Synthetic source guidance · {RULE_TITLE}'
    old = '## Alpha\n' + HEADER
    new = old + f'| ON-31 | security training | HR | safer setup | {tokens} |\n'
    if op == 'modify':
        old += '| ON-31 | security training | HR | original | old |\n'
    docs = (doc('onboarding-checklist', 'v1', 1, 9, body=old, kind='template',
                item_ids=('ON-31',) if op == 'modify' else ()),
            doc('onboarding-checklist', 'v2', 9, body=new, kind='template', item_ids=('ON-31',)),
            doc('synthetic-policy', 'p1', 5, item_ids=('ON-31',)),
            doc('companion', 'r1', 1, **(rule_updates or {})), *extra)
    return KnowledgeBase(docs), checklist(op=op)


def run(kb, parents, *, previous=None, drafter=object(), decisions=None):
    return module.build_freshness(EmptyCollector(), {}, kb, instant(),
                                 prev=previous or snapshot(parents), drafter=drafter,
                                 runner='pipeline', rules_version='synthetic', decisions=decisions)


def companions(result):
    return [p for p in result.proposals if p.target.doc_id == 'companion']


@pytest.mark.parametrize('op', ['add', 'modify'])
def test_confirmed_row_creates_contract_valid_companion(op):
    kb, parent = fixture(op=op)
    first = run(kb, [parent])
    p, = companions(first)
    assert p.proposal_id == 'companion@synthetic-policy@p1/part-1/modify'
    assert p.target.model_dump() == dict(doc_id='companion', title=RULE_TITLE, owner='규정 페이지 담당자',
                                       version='r1', item_id=None, section='함께 안내된 원본')
    assert p.op == 'modify' and p.judgement == '확정' and p.reason is None
    assert p.quote is None and p.retro == [] and p.check.method == 'text'
    assert p.check.text == p.proposed
    for text in (p.current, p.proposed):
        assert all(value in text for value in (RULE_TITLE, 'r1', SOURCE_TITLE, '2026-02-05', 'ON-31'))
        assert 'Synthetic content' not in text
    assert set(p.evidence_refs) == {parent.proposal_id, 'kms:synthetic-policy@p1', 'kms:companion@r1'}
    assert p.reflection.status == '남음' and p.reflection.observed is None
    assert FreshnessFile.model_validate_json(first.model_dump_json()) == first
    assert run(kb, [], previous=first) == first


@pytest.mark.parametrize('start', [5, 6, 10, 11])
def test_reflection_uses_version_dates_and_preserves_judgement(start):
    kb, parent = fixture()
    p, = companions(run(kb, [parent]))
    later = doc('companion', 'r2', start, body=p.proposed)
    kb = KnowledgeBase(tuple(d.model_copy(update={'effective_to': date(2026, 2, start)})
                             if d.id == 'companion' else d for d in kb.docs) + (later,))
    result = reflect(p, kb, [], {}, instant(), {})
    assert result.judgement == '확정' and result.reason is None
    assert result.reflection.status == ('확인 필요' if start <= 10 else '남음')
    assert result.reflection.observed_version == ('r2' if start <= 10 else 'r1')
    assert result.reflection.observed is None
    assert result.reflection.reason == ('원본 뒤 판이 있으나 내용 대조는 담당자 확인' if start <= 10 else None)


@pytest.mark.parametrize('tokens', ['Unrelated guidance · ' + RULE_TITLE,
                                     'Syn · ' + RULE_TITLE, SOURCE_TITLE,
                                     SOURCE_TITLE + ' · ' + RULE_TITLE + ' suffix'])
def test_unrelated_or_short_tokens_do_not_create(tokens):
    kb, parent = fixture(tokens=tokens)
    assert companions(run(kb, [parent])) == []


@pytest.mark.parametrize('updates', [dict(kind='policy'), dict(access_scope='code_only'),
    dict(body='labels.jsonl'), dict(effective_from=date(2026, 2, 5)),
    dict(effective_from=date(2026, 2, 11)), dict(effective_to=date(2026, 2, 9))])
def test_ineligible_companions_are_excluded(updates):
    kb, parent = fixture(rule_updates=updates)
    assert companions(run(kb, [parent])) == []


def test_disabled_unconfirmed_and_missing_row_are_excluded():
    kb, parent = fixture()
    assert companions(run(kb, [parent], drafter=None)) == []
    # 원본 항목 메타데이터도 없어 반영 확인 후 확정이 되지 않는 후보.
    pending = ChangeProposal.model_validate(parent.model_dump() | {
        'judgement': '확인 필요', 'reason': 'Synthetic uncertainty',
        'check': parent.check.model_dump() | {'fields': {'담당': 'absent'}}})
    kb = KnowledgeBase(tuple(d.model_copy(update={'item_ids': (), 'body': 'Unrelated'})
                             if d.id == 'synthetic-policy' else d for d in kb.docs))
    assert companions(run(kb, [pending])) == []
    kb, parent = fixture(op='add')
    kb = KnowledgeBase(tuple(d.model_copy(update={'body': '## Alpha\n' + HEADER, 'item_ids': ()})
                             if d.id == 'onboarding-checklist' and d.version == 'v2' else d for d in kb.docs))
    assert companions(run(kb, [parent])) == []


def test_nfc_tokens_and_last_pre_source_version():
    title = '합성 규정 안내서'
    kb, parent = fixture(tokens=f' Synthetic source guidance · {unicodedata.normalize("NFD", title)} ')
    docs = tuple(d.model_copy(update={'title': title, 'effective_to': date(2026, 2, 3)})
                 if d.id == 'companion' else d for d in kb.docs)
    kb = KnowledgeBase(docs + (doc('companion', 'r2', 3, title=title),))
    p, = companions(run(kb, [parent]))
    assert p.target.version == 'r2' and p.target.title == title


def test_additional_parent_updates_evidence_without_duplicates():
    kb, parent = fixture()
    first = run(kb, [parent])
    extra = checklist('ON-46')
    kb = KnowledgeBase(tuple(d.model_copy(update={
        'body': d.body + f'| ON-46 | Setup | HR | {"original" if d.version == "v1" else "safer setup"} | Synthetic source guidance · {RULE_TITLE} |\n',
        'item_ids': (*d.item_ids, 'ON-46')}) if d.id == 'onboarding-checklist' else d for d in kb.docs))
    second = run(kb, [], previous=snapshot(first.proposals + [extra]))
    p, = companions(second)
    assert set(p.evidence_refs) >= {parent.proposal_id, extra.proposal_id}
    assert p.proposal_id == companions(first)[0].proposal_id
    assert run(kb, [], previous=second) == second


def test_rule_presence_does_not_change_drafter_inputs_or_sources():
    kb, _ = fixture()
    calls = []
    class RecordingDrafter:
        def draft(self, source, template, *, as_of):
            calls.append((source, template, as_of, build_draft_context(source, template, as_of=as_of)))
            return SimpleNamespace(model='synthetic', prompt_version='synthetic', attempts=0, drafts=())
    plain = KnowledgeBase(tuple(d for d in kb.docs if d.kind != 'rule'))
    for base in (plain, kb):
        module.build_freshness(EmptyCollector(), {}, base, instant(5), prev=None,
                              drafter=RecordingDrafter(), runner='pipeline', rules_version='synthetic')
    assert len(calls) == 2 and calls[0] == calls[1]
    assert detect_signals([], plain, instant()) == detect_signals([], kb, instant())
    assert unlinked_knowledge(plain, [], instant(), since=date(2026, 2, 1)) == unlinked_knowledge(kb, [], instant(), since=date(2026, 2, 1))
    assert template_diff_impacts(plain, instant()) == template_diff_impacts(kb, instant())


@pytest.mark.parametrize('value', [None, '', 'Synthetic team'])
def test_management_property_is_ignored_and_unknown_still_rejected(value):
    properties = {'문서 ID': 'synthetic', '판': 'v1', '적용일': '2026-02-01',
                  '제목': 'Synthetic', 'AI 열람': '허용', '관리': value}
    validate_properties(properties, 'synthetic')
    assert '관리' not in NotionProperties.model_validate(properties).model_dump(by_alias=True)
    with pytest.raises(NotionReadError, match='unknown_property'):
        validate_properties(properties | {'미지 속성': object()}, 'synthetic')


@pytest.mark.parametrize('value', [[], ['Synthetic team'], {},
    {'object': 'user', 'id': 'synthetic-person'}, 1, True, object()])
def test_management_property_rejects_non_select_shapes_without_exposing_values(value):
    with pytest.raises(NotionReadError) as error:
        validate_properties({'관리': value}, 'synthetic')
    assert error.value.code == 'unknown_property'
    assert str(error.value) == 'synthetic: unknown_property'


@pytest.mark.parametrize('op', ['add', 'modify'])
@pytest.mark.parametrize('carry', [False, True])
def test_rejected_parent_does_not_create_companion(op, carry):
    from test_reflection import decision

    kb, parent = fixture(op=op)
    previous = run(kb, [parent]) if carry else None
    result = run(kb, [parent], previous=previous,
                 decisions={parent.proposal_id: decision(parent.proposal_id, day=10)})
    assert next(p for p in result.proposals if p.proposal_id == parent.proposal_id).reflection.status == '반영하지 않음'
    assert companions(result) == []


@pytest.mark.parametrize('carry', [False, True])
def test_rejected_parent_is_excluded_from_mixed_evidence(carry):
    from test_reflection import decision

    kb, parent = fixture()
    other = checklist('ON-46')
    kb = KnowledgeBase(tuple(d.model_copy(update={
        'body': d.body + f'| ON-46 | Setup | HR | {"original" if d.version == "v1" else "safer setup"} | Synthetic source guidance · {RULE_TITLE} |\n',
        'item_ids': (*d.item_ids, 'ON-46')}) if d.id == 'onboarding-checklist' else d for d in kb.docs))
    previous = run(kb, [parent, other]) if carry else None
    result = run(kb, [parent, other], previous=previous,
                 decisions={parent.proposal_id: decision(parent.proposal_id, day=10)})
    p, = companions(result)
    assert parent.proposal_id not in p.evidence_refs
    assert other.proposal_id in p.evidence_refs
    assert 'ON-31' not in p.proposed and 'ON-46' in p.proposed


@pytest.mark.parametrize('excluded', ['source', 'checklist', 'same-token', 'other-row'])
def test_only_distinct_same_row_document_tokens_qualify(excluded):
    kb, parent = fixture()
    if excluded == 'source':
        kb = KnowledgeBase(tuple(d for d in kb.docs if d.id != 'companion'))
        kb = KnowledgeBase(tuple(d.model_copy(update={'kind': 'rule', 'title': RULE_TITLE})
                                 if d.id == 'synthetic-policy' else d for d in kb.docs))
    elif excluded == 'checklist':
        kb = KnowledgeBase(tuple(d for d in kb.docs if d.id != 'companion'))
        kb = KnowledgeBase(tuple(d.model_copy(update={'kind': 'rule', 'title': RULE_TITLE})
                                 if d.id == 'onboarding-checklist' else d for d in kb.docs))
    elif excluded == 'same-token':
        kb, parent = fixture(tokens=RULE_TITLE)
        kb = KnowledgeBase(tuple(d.model_copy(update={'title': RULE_TITLE})
                                 if d.id == 'synthetic-policy' else d for d in kb.docs))
    else:
        kb, parent = fixture(tokens=RULE_TITLE)
        kb = KnowledgeBase(tuple(d.model_copy(update={
            'body': d.body + '| ON-46 | Setup | HR | original | Synthetic source guidance |\n',
            'item_ids': (*d.item_ids, 'ON-46')}) if d.id == 'onboarding-checklist' else d for d in kb.docs))
    assert companions(run(kb, [parent])) == []


def test_versions_group_by_source_and_preserve_decisions():
    from test_reflection import decision

    kb, parent = fixture()
    first = run(kb, [parent])
    p, = companions(first)
    rejected = decision(p.proposal_id, day=10)
    result = module.build_freshness(EmptyCollector(), {}, kb, instant(), prev=first,
                                  drafter=object(), runner='pipeline', rules_version='synthetic',
                                  decisions={p.proposal_id: rejected})
    p, = companions(result)
    assert p.reflection.status == '반영하지 않음' and p.reflection.decision == rejected
    assert p.judgement == '확정' and p.reason is None
    second_source = doc('synthetic-policy', 'p2', 6, item_ids=('ON-31',))
    kb = KnowledgeBase(tuple(d.model_copy(update={'effective_to': date(2026, 2, 6)})
                             if d.id == 'synthetic-policy' else d for d in kb.docs) + (second_source,))
    second_parent = checklist(version='p2')
    second_parent = ChangeProposal.model_validate(second_parent.model_dump() | {
        'source': second_parent.source.model_dump() | {'effective_from': date(2026, 2, 6)}})
    result = run(kb, [], previous=snapshot(first.proposals + [second_parent]))
    assert len(companions(result)) == 2
    assert {p.source.version for p in companions(result)} == {'p1', 'p2'}
