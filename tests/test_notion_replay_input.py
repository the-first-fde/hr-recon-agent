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


@pytest.mark.parametrize('platform', [r.sys.platform, 'win32'])
def test_replacement_discards_old_contents_and_failed_build_preserves_old(workspace, monkeypatch, platform):
    monkeypatch.setattr(r.sys, 'platform', platform)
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
def test_paths_fail_before_writes(workspace, bad, symlink_or_skip):
    source = write_mock(workspace / 'data/mock')
    target = workspace / 'data/mock_notion'
    if bad == 'parent':
        source = source / '..' / 'mock'
    elif bad == 'source_link':
        link = workspace / 'data/link'
        symlink_or_skip(link, source, target_is_directory=True)
        source = link
    elif bad == 'output_link':
        symlink_or_skip(target, source, target_is_directory=True)
    elif bad == 'nested_link':
        symlink_or_skip(source / 'nested/link', source / 'cases.json')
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
    # 소속은 E8-34에서 별도로 전달 검증한다. 나머지 관측값이 복사되지 않는지 검사.
    for fields in obs.values['employees'].values():
        fields['소속'] = p.NotionValue(None)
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
    if r.sys.platform == 'win32':
        original_replace = r.os.replace
        # 대상의 백업 이동 전에 실패시켜 기존 폴더 보존을 검증한다.
        def fail_backup(left, right):
            if Path(left) == target:
                assert (target / 'events.jsonl').read_bytes() == before
                raise OSError('synthetic_exchange_failure')
            original_replace(left, right)
        monkeypatch.setattr(r.os, 'replace', fail_backup)
    else:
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
def test_summary_paths_are_checked_before_probe(workspace, monkeypatch, bad, symlink_or_skip):
    args = cli(workspace)
    if bad == 'link':
        (workspace / 'out').mkdir()
        link = workspace / 'out/e829'
        symlink_or_skip(link, workspace / 'data', target_is_directory=True)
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


@pytest.fixture
def publish_scenario(workspace, monkeypatch):
    args = cli(workspace)
    obs = observation()
    for case in allowlist().cases:
        obs.values['employees'][case.name]['고용 형태'] = p.NotionValue(None)
    async def fake_probe(_):
        return obs
    monkeypatch.setattr(r, 'probe_live', fake_probe)
    targets = [workspace / 'data' / name for name in ('mock_notion', 'mock_normal_notion')]
    for index, target in enumerate(targets):
        target.mkdir()
        (target / 'old.txt').write_text(f'previous-{index}\n', encoding='utf-8')
    report = workspace / 'out/e829/summary.json'
    report.parent.mkdir(parents=True)
    report.write_text('previous-summary\n', encoding='utf-8')
    return args, targets, report


def tree_bytes(folder):
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob('*') if path.is_file()}


@pytest.mark.parametrize('first_existed', [True, False])
@pytest.mark.parametrize('platform', [r.sys.platform, 'win32'])
def test_second_publish_failure_restores_first_input(publish_scenario, monkeypatch, capsys, first_existed, platform):
    monkeypatch.setattr(r.sys, 'platform', platform)
    args, targets, report = publish_scenario
    if not first_existed:
        (targets[0] / 'old.txt').unlink()
        targets[0].rmdir()
    before = [tree_bytes(target) for target in targets]
    original_publish = r._publish
    def fail_second(work, target):
        if target == targets[1]:
            assert (targets[0] / 'events.jsonl').exists()
            raise OSError('PRIVATE_SECOND_PUBLISH_FAILURE')
        original_publish(work, target)
    monkeypatch.setattr(r, '_publish', fail_second)
    assert r.main(args) == 2
    assert [tree_bytes(target) for target in targets] == before
    assert targets[0].exists() == first_existed
    assert report.read_text(encoding='utf-8') == 'previous-summary\n'
    assert not list(targets[0].parent.glob('.e829-*'))
    assert capsys.readouterr().err == 'notion_replay_input_failed\n'


def test_windows_second_replace_failure_restores_previous_input(workspace, monkeypatch):
    monkeypatch.setattr(r.sys, 'platform', 'win32')
    source = write_mock(workspace / 'data/mock')
    target = workspace / 'data/mock_notion'
    r.build_input(source, target, frozenset(), DAY)
    before = tree_bytes(target)
    original_replace = r.os.replace
    calls = []
    def fail_install(source, destination):
        calls.append((Path(source), Path(destination)))
        if len(calls) == 2:
            assert not target.exists()
            assert tree_bytes(target.with_name('.mock_notion.old')) == before
            raise OSError('synthetic_install_failure')
        original_replace(source, destination)
    monkeypatch.setattr(r.os, 'replace', fail_install)
    with pytest.raises(OSError, match='synthetic_install_failure'):
        r.build_input(source, target, frozenset({'입사자DB.고용 형태'}), DAY)
    assert len(calls) == 3
    assert tree_bytes(target) == before
    assert not target.with_name('.mock_notion.old').exists()
    assert not list(target.parent.glob('.e829-*'))


def test_windows_second_input_install_failure_rolls_back_both(publish_scenario, monkeypatch, capsys):
    monkeypatch.setattr(r.sys, 'platform', 'win32')
    args, targets, report = publish_scenario
    before = [tree_bytes(target) for target in targets]
    original_replace = r.os.replace
    failed = False
    def fail_second_install(source, destination):
        nonlocal failed
        if Path(destination) == targets[1] and Path(source).name.startswith('.e829-') and not failed:
            failed = True
            assert (targets[0] / 'events.jsonl').read_bytes() == b''
            raise OSError('synthetic_second_install_failure')
        original_replace(source, destination)
    monkeypatch.setattr(r.os, 'replace', fail_second_install)
    assert r.main(args) == 2
    assert failed
    assert [tree_bytes(target) for target in targets] == before
    assert report.read_text(encoding='utf-8') == 'previous-summary\n'
    assert not list(targets[0].parent.glob('.*.old'))
    assert not list(targets[0].parent.glob('.e829-*'))
    assert capsys.readouterr().err == 'notion_replay_input_failed\n'


@pytest.mark.parametrize('platform', ['win32', 'unsupported'])
def test_unsupported_exchange_fails_before_loading_library(monkeypatch, platform):
    monkeypatch.setattr(r.sys, 'platform', platform)
    def forbidden_library(*args, **kwargs):
        pytest.fail('unsupported platforms must not load CDLL(None)')
    monkeypatch.setattr(r.ctypes, 'CDLL', forbidden_library)
    with pytest.raises(OSError, match='atomic_directory_exchange_unavailable'):
        r._exchange(Path('left'), Path('right'))


def test_summary_stage_failure_happens_before_any_input_publish(publish_scenario, monkeypatch, capsys):
    args, targets, report = publish_scenario
    before = [tree_bytes(target) for target in targets]
    calls = []
    original_publish = r._publish
    def track_publish(work, target):
        calls.append(target)
        original_publish(work, target)
    def fail_summary(*args):
        raise OSError('PRIVATE_SUMMARY_WRITE_FAILURE')
    monkeypatch.setattr(r, '_publish', track_publish)
    monkeypatch.setattr(r, '_atomic_text', fail_summary)
    assert r.main(args) == 2
    assert [tree_bytes(target) for target in targets] == before
    assert calls == []
    assert report.read_text(encoding='utf-8') == 'previous-summary\n'
    assert not list(targets[0].parent.glob('.e829-*'))
    assert not list(report.parent.glob('.e829-*'))
    assert capsys.readouterr().err == 'notion_replay_input_failed\n'


@pytest.mark.parametrize('platform', [r.sys.platform, 'win32'])
def test_summary_replace_failure_rolls_back_both_inputs(publish_scenario, monkeypatch, capsys, platform):
    monkeypatch.setattr(r.sys, 'platform', platform)
    args, targets, report = publish_scenario
    before = [tree_bytes(target) for target in targets]
    original_replace = r.os.replace
    def fail_summary_replace(source, destination):
        if Path(destination) == report:
            raise OSError('PRIVATE_SUMMARY_REPLACE_FAILURE')
        original_replace(source, destination)
    monkeypatch.setattr(r.os, 'replace', fail_summary_replace)
    assert r.main(args) == 2
    assert [tree_bytes(target) for target in targets] == before
    assert report.read_text(encoding='utf-8') == 'previous-summary\n'
    assert not list(targets[0].parent.glob('.e829-*'))
    assert not list(targets[0].parent.glob('.*.old'))
    assert not list(report.parent.glob('.e829-*'))
    assert capsys.readouterr().err == 'notion_replay_input_failed\n'


@pytest.mark.parametrize('platform', [r.sys.platform, 'win32'])
def test_rollback_failure_returns_fixed_code_and_keeps_previous_backup(publish_scenario, monkeypatch, capsys, platform):
    monkeypatch.setattr(r.sys, 'platform', platform)
    args, targets, report = publish_scenario
    original_publish = r._publish
    exchanges = []
    def fail_second(work, target):
        if target == targets[1]:
            raise OSError('PRIVATE_SECOND_PUBLISH_FAILURE')
        exchanges.append((work, target))
        if len(exchanges) > 1:
            raise OSError('PRIVATE_ROLLBACK_FAILURE')
        original_publish(work, target)
    monkeypatch.setattr(r, '_publish', fail_second)
    assert r.main(args) == 2
    assert len(exchanges) == 2
    assert (exchanges[0][0] / 'old.txt').read_text(encoding='utf-8') == 'previous-0\n'
    assert (targets[1] / 'old.txt').read_text(encoding='utf-8') == 'previous-1\n'
    assert report.read_text(encoding='utf-8') == 'previous-summary\n'
    assert capsys.readouterr().err == 'notion_replay_input_failed\n'


@pytest.mark.parametrize('platform', [r.sys.platform, 'win32'])
def test_success_stages_summary_before_publish_and_replaces_it_last(publish_scenario, monkeypatch, platform):
    monkeypatch.setattr(r.sys, 'platform', platform)
    args, targets, report = publish_scenario
    original_publish = r._publish
    calls = []
    def check_publish(work, target):
        staged = list(report.parent.glob('.e829-summary-*/summary.json'))
        assert len(staged) == 1
        assert set(json.loads(staged[0].read_text(encoding='utf-8'))) == {'primary', 'normal'}
        assert report.read_text(encoding='utf-8') == 'previous-summary\n'
        calls.append(target)
        original_publish(work, target)
    monkeypatch.setattr(r, '_publish', check_publish)
    assert r.main(args) == 0
    assert calls == targets
    for target in targets:
        assert (target / 'events.jsonl').read_bytes() == b''
        assert not (target / 'old.txt').exists()
    assert json.loads(report.read_text(encoding='utf-8'))['primary']['removed_count'] == 1
    assert not list(targets[0].parent.glob('.e829-*'))
    assert not list(targets[0].parent.glob('.*.old'))
    assert not list(report.parent.glob('.e829-*'))


def test_directory_at_summary_path_is_rejected_before_publish(publish_scenario, monkeypatch):
    args, targets, report = publish_scenario
    before = [tree_bytes(target) for target in targets]
    report.unlink()
    report.mkdir()
    def forbidden_publish(*args):
        pytest.fail('invalid summary path must be rejected before publishing')
    monkeypatch.setattr(r, '_publish', forbidden_publish)
    assert r.main(args) == 2
    assert [tree_bytes(target) for target in targets] == before
    assert report.is_dir()


@pytest.mark.parametrize('department', ['가상개발팀', None, ''])
def test_observed_department_written_only_when_present(workspace, monkeypatch, department):
    args = cli(workspace)
    obs = observation()
    for case in allowlist().cases:
        obs.values['employees'][case.name].pop('소속', None)
    if department is not None:
        obs.values['employees']['가상하나']['소속'] = p.NotionValue(department)
    async def synthetic_probe(_):
        return obs
    monkeypatch.setattr(r, 'probe_live', synthetic_probe)
    assert r.main(args) == 0
    primary = json.loads((workspace / 'data/mock_notion/cases.json').read_text(encoding='utf-8'))[0]
    normal = json.loads((workspace / 'data/mock_normal_notion/cases.json').read_text(encoding='utf-8'))[0]
    if department:
        assert primary['department'] == department
    else:
        assert 'department' not in primary
    assert 'department' not in normal
