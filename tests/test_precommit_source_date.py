"""E8-30-10: source dates gate both precommit judgment paths."""
from datetime import date

import pytest

from recon.freshness import precommit_confirmed
from recon.knowledge import KnowledgeBase
from recon.proposals import _KnowledgeLink, to_proposals
from recon.reflection import reflect
from test_precommit import document, draft, instant
from recon.knowledge import CHECKLIST_DOC_ID


@pytest.mark.parametrize('source_day,confirmed', [(1, False), (2, False), (3, True)])
@pytest.mark.parametrize('op', ['modify', 'remove'])
def test_source_date_gates_both_paths(source_day, confirmed, op):
    body = '| ID | 항목 | 담당 | 비고 |\n| --- | --- | --- | --- |\n'
    body += '| ON-01 | abcdefg | HR | original |\n'
    body += ''.join(f'| ON-{i:02} | unrelated | HR | original |\n' for i in range(2, 14))
    template = document(CHECKLIST_DOC_ID, body, 'template',
                        effective_from=date(2026, 2, 2),
                        item_ids=tuple(f'ON-{i:02}' for i in range(1, 14)))
    source = document('synthetic-policy', 'abcdefg', effective_from=date(2026, 2, source_day))
    kb = KnowledgeBase((source, template))
    assert precommit_confirmed(op, 'ON-01', 'abc', source, template) is confirmed
    proposal, = to_proposals(_KnowledgeLink(source, ()), [draft(op)], kb, [], {}, instant())
    expected = '확정' if confirmed else '확인 필요'
    assert proposal.judgement == expected
    previously_confirmed = proposal.model_copy(update={'judgement': '확정', 'reason': None})
    rebuilt = reflect(previously_confirmed, kb, [], {}, instant(11), {})
    assert rebuilt.judgement == expected
    assert rebuilt.reason == proposal.reason
