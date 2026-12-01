"""E4-07: 합성 데이터로 검색 평가·누출 탐지·보고서 경계를 검증한다."""
import ast
import builtins
import inspect
import json
from datetime import date
from pathlib import Path

import pytest

from eval import retrieval_eval as evaluation
from recon.context import ContextBudget, Slot
from recon.knowledge import KnowledgeBase

DAY = date(2026, 11, 19)


def test_recall_is_scored_after_retrieval(tmp_path, monkeypatch):
    kb, queries, labels = evaluation.synthetic_fixture(tmp_path)
    assert len(queries) >= 5
    assert 'labels' not in inspect.signature(evaluation.run_queries).parameters
    runs = evaluation.run_queries(kb, queries)
    monkeypatch.setattr(evaluation, 'retrieve', lambda *a, **k: pytest.fail('late retrieval'))
    results = evaluation.score_recall(runs, labels)
    by_id = {row.query_id: row for row in results}
    assert by_id['tie'].recall_at_k == {1: 0.5, 3: 1.0, 5: 1.0}
    assert by_id['miss'].recall_at_k == {1: 0.0, 3: 0.0, 5: 0.0}
    assert by_id['miss'].missed_at_k[5] == ('alpha',)
    assert by_id['tie'].refs[:2] == ('kms:alpha@v1', 'kms:beta@v1')
    assert all(row.purpose == 'llm' and row.top_k == 5 for row in results)


def test_synthetic_report_boundaries_and_denominators(tmp_path):
    report = evaluation.run_synthetic(tmp_path)
    assert report.mode == 'synthetic'
    assert report.query_count >= 5 and report.expected_documents >= 5
    assert report.leaks.total == 0
    assert report.blocked['answer_marker'] >= 3
    assert report.blocked['dm'] >= 1
    assert all(report.leaks.denominators[key] > 0 for key in evaluation.LEAK_TYPES)
    assert report.context.groundedness == 1.0
    assert report.context.contexts > 0
    assert report.compression_context.budget_dropped_refs > 0
    assert any('토큰 아님' in note for note in report.notes)


def test_audits_detect_each_leak_and_ungrounded_quote(tmp_path):
    kb, queries, _ = evaluation.synthetic_fixture(tmp_path)
    runs = evaluation.run_queries(kb, queries)
    candidate = runs[0].candidates[0]
    private = next(doc for doc in kb.docs if doc.access_scope == 'code_only')
    bad = candidate.model_copy(update={
        'doc_id': private.id, 'version': private.version,
        'ref': f'kms:{private.id}@{private.version}', 'source': 'labels.jsonl',
    })
    leaks = evaluation.audit_candidates((bad,), kb, date(2025, 1, 1))
    assert leaks.code_only == leaks.invalid_version == leaks.answer_marker == 1
    case, event, history = evaluation.synthetic_events()
    bundle = evaluation.make_context(kb, queries[0].query, case, event, history)
    text = json.dumps([{'ref': 'bad-ref', 'quote': 'INVENTED_QUOTE'}])
    bad_slot = Slot(id='S4', name='선행 증거', text=text, chars=len(text), refs=('bad-ref',))
    bad_bundle = bundle.model_copy(update={
        'slots': tuple(bad_slot if slot.id == 'S4' else slot for slot in bundle.slots),
    })
    leaks, stats = evaluation.audit_context(
        bad_bundle, injected_refs={'dm': ('bad-ref',), 'future': ('bad-ref',),
                                   'other_case': ('bad-ref',), 'answer_marker': ('bad-ref',)},
        as_of=DAY, sources=evaluation.source_map(kb, []) | {'bad-ref': event},
    )
    assert leaks.dm == leaks.future == leaks.other_case == leaks.answer_marker == 1
    assert stats.ungrounded_refs == ('bad-ref',)
    assert stats.groundedness < 1
    assert stats.total.minimum == sum(map(len, bad_bundle.render()))
    assert stats.slots['S4'].median == len(text)


def test_render_only_leak_and_redacted_grounding(tmp_path):
    kb, queries, _ = evaluation.synthetic_fixture(tmp_path)
    case, event, _ = evaluation.synthetic_events()
    phone = '-'.join(('010', '0000', '0000'))
    prior = event.model_copy(update={'ref': 'redacted', 'text': phone})
    bundle = evaluation.make_context(kb, queries[0].query, case, event, [prior])
    leaks, stats = evaluation.audit_context(bundle, injected_refs={}, as_of=DAY,
                                           sources=evaluation.source_map(kb, [event, prior]))
    assert leaks.total == 0 and stats.groundedness == 1
    changed = bundle.slots[0].model_copy(update={'text': 'hidden-in-render'})
    bundle = bundle.model_copy(update={'slots': (changed,) + bundle.slots[1:]})
    leaks, _ = evaluation.audit_context(bundle, injected_refs={'dm': ('hidden-in-render',)},
                                       as_of=DAY, sources={})
    assert leaks.dm == 1


def test_local_missing_paths_never_falls_back_or_writes(tmp_path):
    with pytest.raises(FileNotFoundError) as caught:
        evaluation.run_local(tmp_path, DAY, DAY)
    assert 'knowledge' in str(caught.value) and 'events.jsonl' in str(caught.value)
    assert not list(tmp_path.iterdir())


def local_fixture(root):
    knowledge = root / 'knowledge'
    knowledge.mkdir()
    evaluation.synthetic_fixture(knowledge)
    case, event, history = evaluation.synthetic_events()
    mock = root / 'mock'
    mock.mkdir()
    (mock / 'cases.json').write_text(json.dumps([case.model_dump(mode='json')]), encoding='utf-8')
    for name, events in [('events.jsonl', [event]), ('blocked_dm.jsonl', [history[0]]),
                         ('distractors.jsonl', []), ('checklist.jsonl', [])]:
        (mock / name).write_text('\n'.join(e.model_dump_json() for e in events), encoding='utf-8')
    (mock / 'labels.jsonl').write_text('DO_NOT_OPEN', encoding='utf-8')
    return root


def test_local_full_day_loop_and_no_label_reads(tmp_path, monkeypatch):
    root = local_fixture(tmp_path)
    original = builtins.open
    original_io = __import__('io').open

    def guarded(opener):
        def open_(file, *args, **kwargs):
            assert 'labels.jsonl' not in str(file) and 'ground_truth' not in str(file)
            return opener(file, *args, **kwargs)
        return open_

    monkeypatch.setattr(builtins, 'open', guarded(original))
    monkeypatch.setattr(__import__('io'), 'open', guarded(original_io))
    report = evaluation.run_local(root, DAY, date(2026, 11, 20))
    assert report.days == 2 and report.query_count == 2
    assert report.recall_status == 'N/A' and not report.queries
    assert report.leaks.total == 0 and report.leaks.denominators['dm'] == 2
    assert report.leaks.denominators['other_case'] == 2
    assert report.context.contexts == 2
    assert report.context.groundedness == 1.0
    assert any('개발용' in note for note in report.notes)


def test_report_no_body_and_separate_mode_paths(tmp_path):
    report = evaluation.run_synthetic(tmp_path / 'fixture')
    out = tmp_path / 'out'
    evaluation.write_report(report, out)
    evaluation.write_report(report.model_copy(update={'mode': 'local'}), out)
    for mode in evaluation.MODES:
        path = out / mode
        raw = (path / 'report.json').read_text(encoding='utf-8')
        assert 'SYNTHETIC_BODY_SENTINEL' not in raw
        assert '가상하나' not in raw and 'quote' not in json.loads(raw)
        assert (path / 'report.md').exists()
        assert json.loads(raw)['mode'] == mode


def test_cli_requires_mode_and_local_only_dates():
    with pytest.raises(SystemExit):
        evaluation.main([])
    with pytest.raises(SystemExit):
        evaluation.main(['--mode', 'synthetic', '--from', DAY.isoformat()])


def test_no_runtime_or_network_imports():
    tree = ast.parse(Path(evaluation.__file__).read_text(encoding='utf-8'))
    imports = [node.module or '' for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    imports += [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
    assert not any(any(part in name.split('.') for part in (
        'anthropic', 'pipeline', 'judge', 'requests', 'httpx', 'socket', 'urllib',
    )) for name in imports)


def test_version_refs_are_matched_as_whole_refs(tmp_path):
    kb, queries, _ = evaluation.synthetic_fixture(tmp_path)
    case, event, _ = evaluation.synthetic_events()
    bundle = evaluation.make_context(kb, queries[-1].query, case, event, [])
    leak, stats = evaluation.audit_context(bundle, injected_refs={}, as_of=DAY,
                                          sources=evaluation.source_map(kb, [event]))
    assert leak.invalid_version == 0
    assert stats.groundedness == 1.0


def test_labels_are_read_only_after_all_context_calls(tmp_path, monkeypatch):
    real_fixture = evaluation.synthetic_fixture
    real_build = evaluation.build_context
    scored = False
    contexts = 0

    class Labels(dict):
        def __getitem__(self, key):
            nonlocal scored
            assert contexts >= 6
            scored = True
            return super().__getitem__(key)

    def fixture(root):
        kb, queries, labels = real_fixture(root)
        return kb, queries, Labels(labels)

    def build(**kwargs):
        nonlocal contexts
        assert not scored
        contexts += 1
        assert 'labels' not in kwargs
        return real_build(**kwargs)

    monkeypatch.setattr(evaluation, 'synthetic_fixture', fixture)
    monkeypatch.setattr(evaluation, 'build_context', build)
    evaluation.run_synthetic(tmp_path)
    assert scored and contexts >= 6


def test_cli_leak_exit_and_missing_paths(tmp_path, monkeypatch, capsys):
    report = evaluation.run_synthetic(tmp_path / 'fixture')
    leak = evaluation.LeakCounts(dm=1, failure_refs=('fake-dm-ref',))
    monkeypatch.setattr(evaluation, 'run_synthetic', lambda _: report.model_copy(update={'leaks': leak}))
    monkeypatch.setattr(evaluation, 'OUT_ROOT', tmp_path / 'out')
    assert evaluation.main(['--mode', 'synthetic']) == 1
    monkeypatch.setattr(evaluation, 'ROOT', tmp_path)
    monkeypatch.chdir(tmp_path)
    assert evaluation.main(['--mode', 'local']) == 1
    output = capsys.readouterr().out
    assert 'data/mock/events.jsonl' in output
    assert str(tmp_path) not in output
    assert '\\' not in output


def test_frozen_reports_and_budget_drop_ratio(tmp_path):
    from pydantic import ValidationError

    report = evaluation.run_synthetic(tmp_path)
    with pytest.raises(ValidationError):
        report.mode = 'local'
    with pytest.raises(ValidationError):
        report.leaks.dm = 1
    assert 0 < report.compression_context.budget_drop_ratio <= 1
    assert report.compression_context.budget_drop_ratio == (
        report.compression_context.budget_dropped_refs / report.compression_context.eligible_refs)


def test_synthetic_reports_the_actual_compression_budget(tmp_path):
    report = evaluation.run_synthetic(tmp_path)
    assert report.compression_budget.history == 0
    assert report.compression_context.slots['S4'].maximum <= report.compression_budget.history
    assert report.budget == ContextBudget()
    assert report.context.slots['S4'].maximum > 0


@pytest.mark.parametrize('category', ['dm', 'future', 'other_case'])
def test_r1_synthetic_detects_disabled_history_filter(tmp_path, monkeypatch, category):
    import recon.context as context

    select = context._select_history
    target = {'dm': 'synthetic-dm', 'future': 'synthetic-future',
              'other_case': 'synthetic-other'}[category]

    def unfiltered(history, event, cases):
        rows, dropped = select(history, event, cases)
        for prior in history:
            if prior.ref == target:
                rows.append({'ref': prior.ref, 'quote': prior.text or '',
                             'ts': prior.ts.isoformat(), 'channel': prior.channel, 'kind': prior.kind})
        return rows, tuple(ref for ref in dropped if ref != target)

    monkeypatch.setattr(context, '_select_history', unfiltered)
    report = evaluation.run_synthetic(tmp_path)
    assert getattr(report.leaks, category) >= 1
    assert target in report.failure_refs


def test_r1_leak_and_compression_measurements_are_separate(tmp_path):
    report = evaluation.run_synthetic(tmp_path)
    assert report.budget == ContextBudget()
    assert report.context.slots['S4'].maximum > 0
    assert report.compression_budget.history == 0
    assert report.compression_context.slots['S4'].maximum == 0
    assert report.compression_context.budget_dropped_refs > 0
    assert any('누출' in note and '압축' in note for note in report.notes)


def replace_slot(bundle, slot_id, text, refs):
    slot = next(slot for slot in bundle.slots if slot.id == slot_id)
    changed = slot.model_copy(update={'text': text, 'chars': len(text), 'refs': refs})
    return bundle.model_copy(update={
        'slots': tuple(changed if slot.id == slot_id else slot for slot in bundle.slots)})


@pytest.mark.parametrize('category', ['code_only', 'invalid_version', 'future'])
def test_r1_context_leaks_from_sources_without_injection(tmp_path, category):
    kb, queries, _ = evaluation.synthetic_fixture(tmp_path)
    case, event, history = evaluation.synthetic_events()
    bundle = evaluation.make_context(kb, queries[0].query, case, event, [])
    if category == 'future':
        source = history[2]
        ref, body, slot_id = source.ref, source.text, 'S4'
    else:
        source = next(doc for doc in kb.docs if (
            doc.access_scope == 'code_only' if category == 'code_only' else doc.version == 'v3'))
        ref, body, slot_id = f'kms:{source.id}@{source.version}', source.body, 'S3'
    bundle = replace_slot(bundle, slot_id, json.dumps([{'ref': ref, 'quote': body}]), (ref,))
    leak, _ = evaluation.audit_context(bundle, injected_refs={}, as_of=DAY,
                                       sources=evaluation.source_map(kb, [event, *history]))
    assert getattr(leak, category) == 1
    assert leak.denominators[category] > 0 and ref in leak.failure_refs


@pytest.mark.parametrize('text', ['plain text', '{}', '[', '[42]', '[{"ref":"bad-ref"}]'])
def test_r1_malformed_quote_slots_fail_closed(tmp_path, text):
    kb, queries, _ = evaluation.synthetic_fixture(tmp_path)
    case, event, _ = evaluation.synthetic_events()
    bundle = evaluation.make_context(kb, queries[0].query, case, event, [])
    bundle = replace_slot(bundle, 'S4', text, ('bad-ref',))
    _, stats = evaluation.audit_context(bundle, injected_refs={}, as_of=DAY,
                                        sources=evaluation.source_map(kb, [event]))
    assert 'bad-ref' in stats.ungrounded_refs
    assert stats.groundedness < 1


def test_r1_empty_quotes_are_excluded_from_denominator(tmp_path):
    kb, queries, _ = evaluation.synthetic_fixture(tmp_path)
    case, event, _ = evaluation.synthetic_events()
    bundle = evaluation.make_context(kb, queries[0].query, case, event, [])
    ref = 'kms:alpha@v1'
    bundle = replace_slot(bundle, 'S3', json.dumps([{'ref': ref, 'quote': ''}]), (ref,))
    _, stats = evaluation.audit_context(bundle, injected_refs={}, as_of=DAY,
                                        sources=evaluation.source_map(kb, [event]))
    assert stats.quotes == stats.grounded_quotes == 0
    assert stats.groundedness is None and not stats.ungrounded_refs


def test_r1_query_results_record_actual_call_parameters(tmp_path, monkeypatch):
    from dataclasses import replace

    kb, queries, labels = evaluation.synthetic_fixture(tmp_path)
    query = replace(queries[0], purpose='code', top_k=1)
    calls = []
    retrieve = evaluation.retrieve

    def spy(*args, **kwargs):
        calls.append((kwargs['purpose'], kwargs['top_k']))
        return retrieve(*args, **kwargs)

    monkeypatch.setattr(evaluation, 'retrieve', spy)
    runs = evaluation.run_queries(kb, [query])
    result = evaluation.score_recall(runs, labels)[0]
    assert calls == [('code', 1)]
    assert (result.purpose, result.top_k) == calls[0]


def test_r1_context_audit_helpers_have_bounded_size():
    tree = ast.parse(Path(evaluation.__file__).read_text(encoding='utf-8'))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    for name in ('audit_context', 'context_forbidden_refs', 'context_leaks',
                 'context_grounding', 'context_size_stats'):
        node = functions[name]
        assert node.end_lineno - node.lineno + 1 <= 50


def test_r77_cli_paths_are_relative_to_repository(tmp_path, monkeypatch):
    root = Path(evaluation.__file__).resolve().parents[1]
    report = evaluation.run_synthetic(tmp_path / 'fixture')
    calls = []
    writes = []
    monkeypatch.setattr(evaluation, 'run_local', lambda *args: calls.append(args) or report)
    monkeypatch.setattr(evaluation, 'write_report', lambda *args: writes.append(args))
    monkeypatch.chdir(tmp_path)

    assert evaluation.main(['--mode', 'local']) == 0
    assert evaluation.ROOT == root
    assert calls == [(root / 'data', evaluation.START, evaluation.END)]
    assert writes == [(report, root / 'out/eval/retrieval')]


@pytest.mark.parametrize('count', [0, 1])
def test_r77_zero_opportunities_display_na_without_changing_json(
        tmp_path, monkeypatch, capsys, count):
    report = evaluation.run_synthetic(tmp_path / 'fixture')
    denominators = dict.fromkeys(evaluation.LEAK_TYPES, 0)
    denominators['dm'] = 2
    leaks = evaluation.LeakCounts(dm=count, denominators=denominators)
    report = report.model_copy(update={'leaks': leaks})
    monkeypatch.setattr(evaluation, 'run_synthetic', lambda _: report)
    out = tmp_path / 'out'
    monkeypatch.setattr(evaluation, 'OUT_ROOT', out)

    assert evaluation.main(['--mode', 'synthetic']) == int(count > 0)
    console = capsys.readouterr().out
    markdown = (out / 'synthetic/report.md').read_text(encoding='utf-8')
    raw = json.loads((out / 'synthetic/report.json').read_text(encoding='utf-8'))
    for category in evaluation.LEAK_TYPES:
        if category == 'dm':
            assert f'dm={count} (분모=2)' in console
            assert f'| dm | {count} | 2 |' in markdown
        else:
            assert f'{category}=N/A (기회 없음)' in console
            assert f'| {category} | N/A (기회 없음) | 0 |' in markdown
        assert raw['leaks'][category] == getattr(leaks, category)
    assert raw['leaks']['denominators'] == denominators
