import json
import logging
from itertools import permutations

import pytest

from recon.drafter import Drafter
from recon.output import ChangeProposal
from recon.proposals import _merge_duplicate_draft_adds, build_freshness
from test_drafter import FakeClient, check, draft, kb, no_network
from test_proposals import SyntheticCollector, instant
from test_reflection import decision, proposal


def candidate(number, text, keywords, **changes):
    data = proposal('new_item', keywords=keywords).model_dump()
    data['proposal_id'] = f'onboarding-checklist@synthetic-policy@p1/new-{number}/add'
    data['target']['doc_id'] = 'onboarding-checklist'
    data['proposed'] = text
    data['judgement'] = '확인 필요'
    data['reason'] = 'Synthetic review'
    for key, value in changes.items():
        if key in ('target', 'source', 'reflection'):
            data[key].update(value)
        else:
            data[key] = value
    data['proposal_id'] = data['proposal_id'].replace('@p1/', f"@{data['source']['version']}/")
    return ChangeProposal.model_validate(data)


def merge(items, protected=()):
    return _merge_duplicate_draft_adds({p.proposal_id: p for p in items}, set(protected))


def test_containment_and_log(caplog):
    a = candidate(1, 'Alpha', ['alpha'])
    b = candidate(2, 'alpha steps', ['steps'])
    with caplog.at_level(logging.INFO):
        assert list(merge([a, b])) == [a.proposal_id]
    assert 'reason=duplicate_draft_add' in caplog.text


@pytest.mark.parametrize('change', [
    {'target': {'section': 'Beta'}},
    {'source': {'version': 'p2'}},
    {'proposed': 'unrelated'},
    {'judgement': '확정', 'reason': None},
])
def test_distinct_or_protected_candidates_remain(change):
    a = candidate(1, 'Alpha', ['alpha'])
    b = candidate(2, 'alpha steps', ['steps'], **change)
    assert len(merge([a, b])) == 2
    assert len(merge([a, candidate(2, 'alpha steps', ['steps'])], [a.proposal_id])) == 2


def test_decision_alone_protects_candidate():
    a = candidate(1, 'alpha', ['alpha'])
    b = candidate(2, 'alpha steps', ['steps'], reflection={
        'status': '반영하지 않음',
        'decision': decision('onboarding-checklist@synthetic-policy@p1/new-2/add')})
    assert len(merge([a, b])) == 2


@pytest.mark.parametrize(('keywords', 'text', 'expected'), [
    (['가'], '가 절차', 2),
    (['가나다'], '가나다 절차', 2),
    (['가나다라'], '가나다라 절차', 1),
    (['가', '나', '다', '라'], '가 나 다 라 절차', 1),
    (['가나다 (v3.2)'], '가나다 절차', 2),
])
def test_normalized_keyword_length_boundary(keywords, text, expected):
    a = candidate(1, 'original', keywords)
    b = candidate(2, text, ['절차'])
    assert len(merge([a, b])) == expected


def test_containment_is_not_transitive():
    a = candidate(1, 'first', ['alpha'])
    b = candidate(2, 'alpha', ['bravo'])
    c = candidate(3, 'bravo', ['charlie'])
    for items in permutations([a, b, c]):
        assert set(merge(items)) == {a.proposal_id, c.proposal_id}


def test_three_candidates_are_order_independent_and_mutual_tie_is_by_id():
    a = candidate(1, 'alpha beta', ['alpha'])
    b = candidate(2, 'alpha beta', ['beta'])
    c = candidate(3, 'alpha gamma', ['gamma'])
    for items in permutations([a, b, c]):
        assert set(merge(items)) == {a.proposal_id}


def test_build_and_carry_forward(kb):
    adds = [draft(op='add', item_id=None, section='Synthetic section', proposed=text,
                  check=check(method='new_item', item_id=None, fields={}, keywords=words))
            for text, words in [('alpha', ['alpha']), ('alpha steps', ['steps'])]]
    client = FakeClient(json.dumps({'drafts': adds}))
    def run(prev, day=10):
        return build_freshness(SyntheticCollector(), {}, kb, instant(day), prev=prev,
                               drafter=Drafter(client), runner='pipeline', rules_version='synthetic')
    first = run(None)
    assert len(first.proposals) == 1
    assert run(first).proposals == first.proposals
    carried = run(first, 11)
    assert [p.proposal_id for p in carried.proposals] == [first.proposals[0].proposal_id]
