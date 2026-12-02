"""E8-26 link checks: fake identifiers only, no live entry point calls."""
import json
from datetime import date
from pathlib import Path

import pytest

from eval import kms_link_probe as p
from recon.knowledge import KnowledgeBase, KnowledgeDoc
from recon.notion import AllowEntry, Allowlist

A = "00000000-0000-0000-0000-000000000001"
B = "00000000-0000-0000-0000-000000000002"


def allow():
    return Allowlist(data_source_id=B, entries=(AllowEntry(doc_id="guide", page_id=A, kind="policy"),))


def knowledge(**changes):
    values = dict(id="guide", kind="policy", title="Synthetic", source="notion:guide", version="v1",
                  effective_from=date(2026, 1, 1), item_ids=(), access_scope="llm_allowed", body="Synthetic", path=Path("fake.md"))
    return KnowledgeBase((KnowledgeDoc(**(values | changes)),))


def test_tag_and_markdown_targets_in_document_order():
    raw = json.dumps({"text": '<content><mention-page url="https://www.notion.so/' + A.replace('-', '') + '">private</mention-page> [x](https://www.notion.so/' + B.replace('-', '') + ') <mention-page>unknown</mention-page></content>'})
    refs = p.extract_link_targets(raw)
    assert [r.kind for r in refs] == ["mention-page", "markdown", "mention-page"]
    assert [r.target_id for r in refs] == [A, B, None]
    assert [p.classify(r, allow(), knowledge(), date(2026, 11, 23)) for r in refs] == ["allowlisted", "not_allowlisted", "unresolved"]


@pytest.mark.parametrize("changes", [{"effective_from": date(2027, 1, 1)}, {"effective_to": date(2026, 2, 1)}, {"access_scope": "code_only"}])
def test_inaccessible_allowed_page_is_unresolved(changes):
    ref = p.extract_link_targets(f'<mention-page id="{A}"/>')[0]
    assert p.classify(ref, allow(), knowledge(**changes), date(2026, 11, 23)) == "unresolved"


def test_survival_public_fields_and_hash_privacy():
    ref = p.extract_link_targets(f'[x](https://www.notion.so/{A.replace("-", "")})')[0]
    assert p.survives(ref, "normalized without link") is False
    assert p.survives(ref, A.replace("-", "")) is True
    row = p.public_row(ref, doc_id="guide", ordinal=1, classification="allowlisted", normalized_text=A)
    assert set(row) == {"doc_id", "ordinal", "kind", "classification", "target_hash", "survives"}
    assert len(row["target_hash"]) == 8
    assert A not in json.dumps(row) and "https:" not in json.dumps(row)
    assert A not in repr(ref)


def test_external_and_malformed_links_do_not_resolve():
    refs = p.extract_link_targets(f'[x](https://example.com/{A}) [y](broken)')
    assert len(refs) == 2
    assert all(r.target_id is None for r in refs)
    assert all(p.classify(r, allow(), knowledge(), date(2026, 11, 23)) == "unresolved" for r in refs)


def test_normalizer_drops_tag_but_preserves_markdown():
    from recon.notion_normalize import NotionFetch, to_knowledge_text
    properties = {"문서 ID": "guide", "판": "v1", "적용일": "2026-01-01", "제목": "Synthetic", "AI 열람": "읽어도 됨"}
    content = f'<mention-page id="{A}">hidden</mention-page>\n[x](https://www.notion.so/{B.replace("-", "")})'
    raw = json.dumps({"text": "<properties>" + json.dumps(properties) + "</properties>\n<content>" + content + "</content>"})
    text = to_knowledge_text(NotionFetch.from_response(raw, "guide"), allow().entries[0])
    refs = p.extract_link_targets(raw)
    assert [p.survives(r, text) for r in refs] == [False, True]
    rows = p.probe(raw, doc_id="guide", allow=allow(), kb=knowledge(), as_of=date(2026, 11, 23), normalized_text=text)
    assert [r["classification"] for r in rows] == ["allowlisted", "not_allowlisted"]
    assert all(r["target_hash"] for r in rows)
    assert "https:" not in json.dumps(rows)


def test_normalized_knowledge_remains_in_memory(tmp_path):
    import yaml
    d = knowledge().docs[0]
    text = '---\n' + yaml.safe_dump(d.model_dump(mode='json', exclude={'body', 'path'})) + '---\n' + d.body
    before = list(tmp_path.iterdir())
    result = p.knowledge_from_texts({'guide': text})
    assert result.docs[0].id == 'guide'
    assert result.docs[0].body == d.body
    assert list(tmp_path.iterdir()) == before


@pytest.mark.parametrize('tags', [
    f'<mention-page id="{A}"/> <mention-page id="{B}">x</mention-page>',
    f'<mention-page id="{A}">x</mention-page> <page id="{B}"/>',
    f'<page id="{A}"/> [x](https://www.notion.so/{B})',
])
def test_mixed_link_forms_preserve_order(tags):
    assert [r.target_id for r in p.extract_link_targets(tags)] == [A, B]


@pytest.mark.parametrize('broken', [None, 'complete', 'source', 'target', 'out_of_contract'])
def test_mock_main_keeps_links_on_normalization_failure(tmp_path, monkeypatch, capsys, broken):
    from eval import kms_rag_baseline as b
    from recon import notion_normalize
    root = tmp_path / 'eval-out'
    monkeypatch.setattr(p, 'LINK_OUT_ROOT', root, raising=False)
    monkeypatch.setattr(notion_normalize, 'OUT_ROOT', tmp_path / 'foreign-out')
    entries = Allowlist(data_source_id=B, entries=(
        AllowEntry(doc_id='onboarding-checklist', page_id=B, kind='template'),
        AllowEntry(doc_id='guide', page_id=A, kind='policy')))
    checklist = knowledge(id='onboarding-checklist', kind='template', source='notion:onboarding-checklist',
                          version='v3.2', item_ids=('ON-30',),
                          body='| ID | Task |\n| --- | --- |\n| ON-30 | 보안 AI 가이드 |\n').docs[0]
    body = checklist.body + f'<mention-page id="{A}"/> [x](https://www.notion.so/00000000000000000000000000000003)'
    if broken == 'complete':
        body = checklist.body + '| ON-32 | 가이드 |\n' + f'<mention-page id="{A}"/><mention-page id="00000000000000000000000000000003"/>'
    elif broken == 'source':
        body += '\n<!-- unsupported -->'
    elif broken == 'out_of_contract':
        body = body.replace('ON-30', 'ON-57')
    raw = {entry.doc_id: b.mcp_fixture(checklist.model_copy(update={'body': body})
           if entry.kind == 'template' else knowledge().docs[0], entry) for entry in entries.entries}
    if broken == 'target':
        raw['guide'] = b.mcp_fixture(knowledge(body='<!-- unsupported -->').docs[0], entries.entries[1])
    monkeypatch.setattr(p, 'load_allowlist', lambda path: entries)
    async def fetch(allowlist):
        assert allowlist == entries
        return raw
    monkeypatch.setattr(p, 'fetch_pages', fetch)
    labels = tmp_path / 'labels.json'
    labels.write_text(json.dumps({'scenarios': {
        'R1': {'docs': ['onboarding-checklist@v3.2'], 'rows': ['ON-30', 'ON-32'],
               'live_after_edit_rows': ['ON-57']},
        'R2': {'docs': ['onboarding-checklist@v3.1'], 'rows': []}, 'R4': None}}), encoding='utf-8')
    before = labels.read_bytes()
    code = p.main(['--allowlist', str(tmp_path / 'mock.yaml'), '--as-of', '2026-11-23',
                   '--labels', str(labels), '--out', str(root / 'link')])
    assert code == (0 if broken == 'complete' else 2 if broken else 1)
    report = json.loads((root / 'link/report.json').read_text(encoding='utf-8'))
    assert [r['classification'] for r in report['links']] == ['allowlisted', 'not_allowlisted']
    source_invalid = broken in ('source', 'out_of_contract')
    assert report['normalization']['onboarding-checklist']['status'] == ('invalid_knowledge' if source_invalid else 'valid')
    assert report['links'][1]['survives'] is (None if source_invalid else broken != 'complete')
    if not source_invalid:
        rows = report['recall']['queries']['R1']['rows']
        assert rows['ranks'] == {'ON-30': 1, 'ON-32': 2 if broken == 'complete' else None}
        assert ('ON-32' in rows['missed']['5']) is (broken != 'complete')
        assert report['status'] == ('equal' if broken == 'complete' else 'different')
    assert labels.read_bytes() == before
    public = capsys.readouterr().out + json.dumps(report)
    assert A not in public and B not in public and 'https:' not in public


def test_cross_worktree_cli_uses_eval_output_root(tmp_path):
    import os
    import subprocess
    import sys
    import tempfile
    from eval.kms_rag_baseline import ROOT, LIVE_ROOT
    # Run the real import layout, while replacing all live fetching with a fixture.
    code = '''import json, socket, sys
from pathlib import Path
from eval import kms_link_probe as p
from recon import notion_normalize
from recon.notion import Allowlist, AllowEntry
socket.create_connection = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network forbidden"))
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network forbidden"))
assert notion_normalize.OUT_ROOT != p.LINK_OUT_ROOT
p.load_allowlist = lambda path: Allowlist(data_source_id="00000000-0000-0000-0000-000000000002", entries=(AllowEntry(doc_id="guide", kind="policy", page_id="00000000-0000-0000-0000-000000000001"),))
async def fetch(allow):
    return {"guide": json.dumps({"text": "<properties>" + json.dumps({"문서 ID":"guide", "판":"v1", "적용일":"2026-01-01", "제목":"Synthetic", "AI 열람":"읽어도 됨"}) + "</properties><content>Synthetic</content>"})}
p.fetch_pages = fetch
result = p.main(["--allowlist", "mock.yaml", "--as-of", "2026-11-23", "--out", sys.argv[1], "--labels", sys.argv[2]])
assert result == 1
assert (Path(sys.argv[1]) / "report.json").is_file()
'''
    labels = tmp_path / 'labels.json'
    labels.write_text(json.dumps({'scenarios': {'R1': {'docs': ['guide@v1'], 'rows': []},
                      'R2': {'docs': ['guide@v1'], 'rows': []}, 'R4': None}}), encoding='utf-8')
    with tempfile.TemporaryDirectory(prefix='link-mock-', dir=ROOT / 'out') as folder:
        result = subprocess.run([sys.executable, '-c', code, folder, str(labels)], cwd=ROOT,
                                env=os.environ | {'PYTHONPATH': os.pathsep.join((str(LIVE_ROOT / 'src'), str(ROOT)))},
                                capture_output=True, encoding='utf-8')
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('name', ['CON', 'nul.txt', 'COM1', 'bad.', 'bad:name'])
def test_link_output_rejects_reserved_paths(tmp_path, monkeypatch, name):
    monkeypatch.setattr(p, 'LINK_OUT_ROOT', tmp_path)
    with pytest.raises(ValueError, match='invalid_path'):
        p.link_output_path(tmp_path / name)


def test_link_output_rejects_links_and_outside(tmp_path, monkeypatch, symlink_or_skip):
    root = tmp_path / 'out'
    root.mkdir()
    target = tmp_path / 'target'
    target.mkdir()
    symlink_or_skip(root / 'linked', target, target_is_directory=True)
    monkeypatch.setattr(p, 'LINK_OUT_ROOT', root)
    for path in (root / 'linked/report', target / 'report'):
        with pytest.raises(ValueError, match='invalid_path'):
            p.link_output_path(path)
