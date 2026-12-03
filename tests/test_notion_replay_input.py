"""E8-29: 합성 관측과 tmp_path만 사용하며 외부 조회는 하지 않는다."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from eval import notion_replay_input as r
from eval import notion_status_parity as p

DAY = date(2026, 11, 23)
IDS = tuple(f'{n:08d}-1111-4111-8111-111111111111' for n in range(1, 5))


def allowlist():
    return p.ParityAllowlist(employees_source_id=IDS[0], requests_source_id=IDS[1], cases=(
        p.ParityCase(name='가상하나', page_id=IDS[2], mock='primary'),
        p.ParityCase(name='가상둘', page_id=IDS[3], mock='normal'),
    ))


def observation():
    a = allowlist()
    values = {source: {c.name: {f: p.NotionValue('NOTION_ONLY') for f in p.FIELDS[source]}
                       for c in a.cases} for source in ('employees', 'requests')}
    for source in ('employees', 'requests'):
        for fields in values[source].values():
            for field in p.ALLOWED_DIFFERENCES.keys() & fields.keys():
                fields[field] = p.NotionValue(None)
    values.update({c.page_id: {f: p.NotionValue(True) for f in p.FIELDS['page']} for c in a.cases})
    return p.LiveObservation('ok', values, {}, '2026-12-03T12:00:00+09:00')


def event(title, *, channel='notion', kind='db_field_set', text='합성 근거', **kwargs):
    return dict(ts='2026-09-01T09:00:00+09:00', channel=channel, kind=kind,
                title=title, text=text, ref='mock-ref', **kwargs)


def write_mock(folder, name='가상하나', events=None):
    folder.mkdir(parents=True)
    case = dict(case_id='synthetic-case', name=name, confirmed_on='2026-08-10', start_on='2026-09-01',
                career=False, laptop=True, first_office_day='2026-09-03', leader='가상리더')
    (folder / 'cases.json').write_text(json.dumps([case], ensure_ascii=False), encoding='utf-8')
    rows = events if events is not None else [event('입사자DB.고용 형태')]
    (folder / 'events.jsonl').write_text(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in rows),
                                       encoding='utf-8', newline='\n')
    (folder / 'checklist.jsonl').write_text('', encoding='utf-8')
    (folder / 'distractors.jsonl').write_text('', encoding='utf-8')
    (folder / 'nested').mkdir()
    (folder / 'nested' / 'cache.txt').write_text('합성 캐시\n', encoding='utf-8')
    return folder


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    from eval import equivalence, kms_security_page
    monkeypatch.setattr(r, 'ROOT', tmp_path)
    monkeypatch.setattr(equivalence, '_checkout_roots', lambda: (tmp_path,))
    monkeypatch.setattr(kms_security_page, 'OUT_ROOT', tmp_path / 'out')
    (tmp_path / 'data').mkdir()
    return tmp_path


def test_empty_titles_aliases_row_fields_and_noncomparable():
    a, obs = allowlist(), observation()
    employee = obs.values['employees'][a.cases[0].name]
    employee.update({'고용 형태': p.NotionValue(None), '수습 종료일': p.NotionValue(''),
                     '소속': p.NotionValue(None, 'invalid_property_value'),
                     '노트북 지급 여부': p.NotionValue(False)})
    obs.values['requests'][a.cases[0].name]['인사근거'] = p.NotionValue(None)
    obs.values[a.cases[0].page_id].update({'규정 읽기': p.NotionValue(False),
                                          '첫 주 목표': p.NotionValue(False),
                                          '업무 도구': p.NotionValue(None, 'checkbox_unmatched')})
    assert r.notion_empty_titles(obs, a.cases[0], a) == frozenset({
        '입사자DB.고용 형태', '입사자DB.수습 기간', '입사자DB.수습 기간 · 종료일',
        '계정·장비요청DB', '가상하나님 온보딩 페이지.규정 읽기', '가상하나님 온보딩 페이지.첫 주 목표'})
    assert not r.notion_empty_titles(obs, a.cases[1], a)


@pytest.mark.parametrize('field', ['요청일자', '인사근거', '신청구분'])
def test_each_request_creation_field_removes_shared_row(field):
    a, obs = allowlist(), observation()
    obs.values['requests'][a.cases[0].name][field] = p.NotionValue('')
    assert r.notion_empty_titles(obs, a.cases[0], a) == frozenset({'계정·장비요청DB'})


def test_build_removes_only_matching_notion_events_and_preserves_bytes(workspace, monkeypatch):
    title = '가상하나님 온보딩 페이지.규정 읽기'
    rows = [event('입사자DB.고용 형태'), event(title, kind='page_checkbox'),
            event('입사자DB.리더'), event(title, channel='gmail', kind='sent'),
            event('계정·장비요청DB', kind='db_row_created'),
            event('계정·장비요청DB', kind='page_created')]
    source = write_mock(workspace / 'data/mock', events=rows)
    # 정답 이름은 합성 sentinel일 뿐이다. 복사 과정이 열지 않는지도 검사한다.
    for name in ('labels.jsonl', 'unobservable.jsonl'):
        (source / name).write_text('DO_NOT_READ', encoding='utf-8')
    original_open = Path.open
    def guarded_open(path, *args, **kwargs):
        assert path.name not in {'labels.jsonl', 'unobservable.jsonl'}
        assert 'ground_truth' not in path.parts
        return original_open(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', guarded_open)
    before = (source / 'events.jsonl').read_bytes().splitlines(keepends=True)
    target = workspace / 'data/mock_notion'
    summary = r.build_input(source, target, frozenset({'입사자DB.고용 형태', title, '계정·장비요청DB'}), DAY)
    assert (target / 'events.jsonl').read_bytes() == b''.join(before[i] for i in (2, 3, 5))
    assert summary.removed_count == 3
    assert set(summary.fields) == {'고용 형태', '규정 읽기', '계정·장비요청DB'}
    for name in ('cases.json', 'checklist.jsonl', 'distractors.jsonl', 'nested/cache.txt'):
        assert (target / name).read_bytes() == (source / name).read_bytes()
    assert not (target / 'labels.jsonl').exists() and not (target / 'unobservable.jsonl').exists()
    assert (source / 'events.jsonl').read_bytes() == b''.join(before)
    assert b'\r' not in (target / 'events.jsonl').read_bytes()


def test_replacement_discards_old_contents_and_failed_build_preserves_old(workspace):
    source = write_mock(workspace / 'data/mock')
    target = workspace / 'data/mock_notion'
    r.build_input(source, target, frozenset(), DAY)
    (target / 'obsolete.txt').write_text('old', encoding='utf-8')
    r.build_input(source, target, frozenset({'입사자DB.고용 형태'}), DAY)
    assert not (target / 'obsolete.txt').exists()
    assert (target / 'events.jsonl').read_bytes() == b''
    (source / 'events.jsonl').write_text('invalid json\n', encoding='utf-8')
    with pytest.raises(ValueError):
        r.build_input(source, target, frozenset(), DAY)
    assert (target / 'events.jsonl').read_bytes() == b''
    assert not list(target.parent.glob('.e829-*'))


@pytest.mark.parametrize('bad', ['parent', 'source_link', 'output_link', 'nested_link', 'ground_truth', 'wrong_output'])
def test_paths_fail_before_writes(workspace, bad):
    source = write_mock(workspace / 'data/mock')
    target = workspace / 'data/mock_notion'
    if bad == 'parent':
        source = source / '..' / 'mock'
    elif bad == 'source_link':
        link = workspace / 'data/link'
        link.symlink_to(source, target_is_directory=True)
        source = link
    elif bad == 'output_link':
        target.symlink_to(source, target_is_directory=True)
    elif bad == 'nested_link':
        (source / 'nested/link').symlink_to(source / 'cases.json')
    elif bad == 'ground_truth':
        source = workspace / 'data/ground_truth'
        source.mkdir()
    else:
        target = workspace / 'data/arbitrary'
    with pytest.raises(ValueError):
        r.build_input(source, target, frozenset(), DAY)
    assert not target.exists() or target.is_symlink()


def cli(workspace):
    config = workspace / 'allow.yaml'
    config.write_text(json.dumps(allowlist().model_dump()), encoding='utf-8')
    sources = [write_mock(workspace / 'data' / folder, c.name) for folder, c in
               zip(('mock', 'mock_normal'), allowlist().cases)]
    return ['--allowlist', str(config), '--mock', str(sources[0]), '--mock-normal', str(sources[1]),
            '--out-summary', str(workspace / 'out/e829'), '--as-of', DAY.isoformat()]


@pytest.mark.parametrize('failure', ['query', 'person', 'private', 'unknown', 'missing_source'])
def test_main_failure_never_builds_inputs(workspace, monkeypatch, failure, capsys):
    args = cli(workspace)
    obs = observation()
    if failure == 'query':
        obs = replace(obs, code='tool_failed')
    elif failure == 'missing_source':
        del obs.values['requests']
    else:
        obs.errors['employees'] = {'person': 'person_property_present', 'private': 'personal_field_present',
                                   'unknown': 'unknown_property'}[failure]
    calls = []
    async def fake_probe(allow):
        calls.append(allow)
        return obs
    monkeypatch.setattr(r, 'probe_live', fake_probe)
    assert r.main(args) == 2
    assert len(calls) == 1
    assert not (workspace / 'data/mock_notion').exists()
    assert not (workspace / 'data/mock_normal_notion').exists()
    assert 'NOTION_ONLY' not in capsys.readouterr().err


@pytest.mark.parametrize("explicit_as_of", [True, False])
def test_main_success_one_probe_summary_has_no_observed_values_names_or_ids(workspace, monkeypatch, explicit_as_of):
    args = cli(workspace)
    if not explicit_as_of:
        args = args[:-2]
    obs = observation()
    obs.values['employees']['가상하나']['고용 형태'] = p.NotionValue(None)
    calls = []
    async def fake_probe(allow):
        calls.append(allow)
        return obs
    monkeypatch.setattr(r, 'probe_live', fake_probe)
    assert r.main(args) == 0 and len(calls) == 1
    assert (workspace / 'data/mock_notion/events.jsonl').read_bytes() == b''
    assert (workspace / 'data/mock_normal_notion/events.jsonl').read_bytes()
    raw = (workspace / 'out/e829/summary.json').read_text(encoding='utf-8')
    summary = json.loads(raw)
    assert summary == {'primary': {'removed_count': 1, 'fields': ['고용 형태']},
                       'normal': {'removed_count': 0, 'fields': []}}
    assert all(s not in raw for s in ('NOTION_ONLY', '가상하나', '가상둘', *IDS))
    for path in (workspace / 'data/mock_notion').rglob('*'):
        if path.is_file():
            assert b'NOTION_ONLY' not in path.read_bytes()
    assert b'\r' not in (workspace / 'out/e829/summary.json').read_bytes()


def test_original_mock_engine_replay_is_byte_identical_after_build(workspace):
    from recon import pipeline
    from recon.collectors import MockCollector
    from eval.replay import replay
    import yaml
    rules = yaml.safe_load((Path(__file__).resolve().parents[1] / 'rules/evidence_rules.yaml')
                           .read_text(encoding='utf-8'))
    source = write_mock(workspace / 'data/mock')
    def run(folder, output):
        replay(MockCollector(folder), rules, DAY, DAY, runner=pipeline.run,
               runner_name='pipeline', run_dir=output)
        return (output / DAY.isoformat() / 'status.json').read_bytes()
    before = run(source, workspace / 'before')
    target = workspace / 'data/mock_notion'
    r.build_input(source, target, frozenset(), DAY)
    assert run(source, workspace / 'after') == before
    assert run(target, workspace / 'copied') == before


def test_atomic_exchange_failure_preserves_existing_directory(workspace, monkeypatch):
    source = write_mock(workspace / 'data/mock')
    target = workspace / 'data/mock_notion'
    r.build_input(source, target, frozenset(), DAY)
    before = (target / 'events.jsonl').read_bytes()
    def fail_exchange(left, right):
        assert (right / 'events.jsonl').read_bytes() == before
        assert (left / 'events.jsonl').read_bytes() == b''
        raise OSError('synthetic_exchange_failure')
    monkeypatch.setattr(r, '_exchange', fail_exchange)
    with pytest.raises(OSError):
        r.build_input(source, target, frozenset({'입사자DB.고용 형태'}), DAY)
    assert (target / 'events.jsonl').read_bytes() == before
    assert not list(target.parent.glob('.e829-*'))


def test_copy_failure_never_publishes_partial_input(workspace, monkeypatch):
    source = write_mock(workspace / 'data/mock')
    target = workspace / 'data/mock_notion'
    def fail_copy(*args):
        raise OSError('synthetic_copy_failure')
    monkeypatch.setattr(r.shutil, 'copyfile', fail_copy)
    with pytest.raises(OSError):
        r.build_input(source, target, frozenset(), DAY)
    assert not target.exists() and not list(target.parent.glob('.e829-*'))


def test_empty_directories_are_copied(workspace):
    source = write_mock(workspace / 'data/mock')
    (source / 'empty').mkdir()
    r.build_input(source, workspace / 'data/mock_notion', frozenset(), DAY)
    assert (workspace / 'data/mock_notion/empty').is_dir()


def test_main_observation_failure_preserves_previous_inputs(workspace, monkeypatch):
    args = cli(workspace)
    target = workspace / 'data/mock_notion'
    r.build_input(workspace / 'data/mock', target, frozenset(), DAY)
    before = (target / 'events.jsonl').read_bytes()
    async def failure(_):
        return replace(observation(), code='tool_failed', values={})
    monkeypatch.setattr(r, 'probe_live', failure)
    assert r.main(args) == 2
    assert (target / 'events.jsonl').read_bytes() == before
    assert not (workspace / 'data/mock_normal_notion').exists()


def test_noncomparable_fields_and_allowlisted_people_are_preserved_in_main(workspace, monkeypatch):
    args = cli(workspace)
    source = workspace / 'data/mock'
    rows = [event('입사자DB.리더'), event('입사자DB.수습 기간 · 종료일'),
            event('가상하나님 온보딩 페이지.규정 읽기', kind='page_checkbox')]
    (source / 'events.jsonl').write_text(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in rows),
                                       encoding='utf-8')
    obs = observation()
    obs.values['employees']['가상하나']['수습 기간'] = p.NotionValue(None, 'invalid_property_value')
    obs.values['employees']['가상하나']['수습 종료일'] = p.NotionValue(None, 'invalid_property_value')
    obs.values[IDS[2]]['규정 읽기'] = p.NotionValue(None, 'checkbox_unmatched')
    async def fake(_):
        return obs
    monkeypatch.setattr(r, 'probe_live', fake)
    assert r.main(args) == 0
    assert (workspace / 'data/mock_notion/events.jsonl').read_bytes() == (source / 'events.jsonl').read_bytes()


@pytest.mark.parametrize('bad', ['link', 'parent', 'outside'])
def test_summary_paths_are_checked_before_probe(workspace, monkeypatch, bad):
    args = cli(workspace)
    if bad == 'link':
        (workspace / 'out').mkdir()
        link = workspace / 'out/e829'
        link.symlink_to(workspace / 'data', target_is_directory=True)
        destination = link
    elif bad == 'parent':
        destination = workspace / 'out/e829/../other'
    else:
        destination = workspace / 'data/report'
    args[7] = str(destination)
    async def forbidden(_):
        pytest.fail('invalid output must be rejected before probing')
    monkeypatch.setattr(r, 'probe_live', forbidden)
    assert r.main(args) == 2
    assert not (workspace / 'data/mock_notion').exists()


@pytest.fixture(autouse=True)
def offline_only(no_external_network):
    """관측은 항상 가짜이며 외부 소켓 연결도 차단한다."""


def test_unchecked_page_changes_engine_status_with_original_evidence(workspace):
    from datetime import datetime
    from recon import pipeline
    from recon.collectors import MockCollector
    import yaml
    rules = yaml.safe_load((Path(__file__).resolve().parents[1] / 'rules/evidence_rules.yaml')
                           .read_text(encoding='utf-8'))
    title = '가상하나님 온보딩 페이지.규정 읽기'
    source = write_mock(workspace / 'data/mock', events=[event(title, kind='page_checkbox')])
    a, obs = allowlist(), observation()
    obs.values[IDS[2]]['규정 읽기'] = p.NotionValue(False)
    target = workspace / 'data/mock_notion'
    r.build_input(source, target, r.notion_empty_titles(obs, a.cases[0], a), DAY)
    at = datetime.fromisoformat('2026-11-23T18:00:00+09:00')
    def item(folder):
        status = pipeline.run(MockCollector(folder), rules, at)
        return next(i for i in status.cases[0].items if i.item_id == 'ON-46')
    before, after = item(source), item(target)
    assert before.status == '완료' and before.evidence[0].ref == 'mock-ref'
    assert before.completed_on == date(2026, 9, 1)
    assert after.status == '지연' and not after.evidence


def test_reference_mock_full_replay_bytes_unchanged(workspace, monkeypatch):
    """선택한 로컬 mock만 읽으며, 모든 출력은 tmp_path에 둔다."""
    import hashlib
    import os
    from datetime import datetime
    from eval import equivalence, replay as replay_module
    from recon import pipeline
    from recon.collectors import MockCollector
    import yaml
    reference = os.environ.get('E829_REFERENCE_MOCK')
    if not reference:
        pytest.skip('E829_REFERENCE_MOCK 미지정: 기준 mock 전체 리플레이는 별도 실행')
    source = Path(reference)
    monkeypatch.setattr(equivalence, '_checkout_roots', lambda: (workspace, source.parent.parent))
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 3, 12, tzinfo=p.KST).astimezone(tz)
    monkeypatch.setattr(replay_module, 'datetime', FrozenDateTime)
    rules = yaml.safe_load((Path(__file__).resolve().parents[1] / 'rules/evidence_rules.yaml')
                           .read_text(encoding='utf-8'))
    names = ('cases.json', 'events.jsonl', 'distractors.jsonl', 'checklist.jsonl')
    def input_hashes():
        return {name: hashlib.sha256((source / name).read_bytes()).hexdigest() for name in names}
    def run(folder, output):
        replay_module.replay(MockCollector(folder), rules, date(2026, 8, 10), DAY,
                             runner=pipeline.run, runner_name='pipeline', run_dir=output)
        return {str(path.relative_to(output)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in output.rglob('*') if path.is_file()}
    original = input_hashes()
    before = run(source, workspace / 'before')
    target = workspace / 'data/mock_notion'
    r.build_input(source, target, frozenset(), DAY)
    assert run(source, workspace / 'after') == before
    assert run(target, workspace / 'copied') == before
    assert input_hashes() == original
