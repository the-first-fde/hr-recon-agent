"""E8-29: Notion의 빈칸만 mock 증거에서 제외하는 리플레이 입력 도구."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
from dataclasses import asdict, dataclass, replace
from datetime import date
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

import yaml

from eval.kms_security_page import _safe_parts
from eval.notion_status_parity import (
    ALLOWED_DIFFERENCES, FIELDS, MOCK_ALIASES, LiveObservation, NotionValue,
    ParityAllowlist, _atomic_text, _events, _mock_fields, _output, _present,
    _select_input, mock_last_values, probe_live,
)
from recon.judge import KST
from recon.notion import _AllowlistLoader

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_NAMES = {'primary': 'mock_notion', 'normal': 'mock_normal_notion'}
SKIP_NAMES = frozenset({'labels.jsonl', 'unobservable.jsonl'})
ROW_TITLE = '계정·장비요청DB'
ROW_FIELDS = frozenset({'인사근거', '신청구분', '요청일자'})


@dataclass(frozen=True)
class Summary:
    removed_count: int
    fields: tuple[str, ...]


def notion_empty_titles(observation: LiveObservation, case, allow) -> frozenset[str]:
    """허용된 관측의 빈칸을 mock 제목으로 변환한다. 값은 반환하지 않는다."""
    if observation.code != 'ok' or observation.errors or case not in allow.cases:
        raise ValueError('observation_failed')
    titles = set()
    for source in FIELDS:
        values = observation.values[case.page_id] if source == 'page' else observation.values[source][case.name]
        if values.keys() - FIELDS[source].keys():
            raise ValueError('unknown_property')
        prefix = {'employees': '입사자DB.', 'requests': ROW_TITLE + '.',
                  'page': f'{case.name}님 온보딩 페이지.'}[source]
        for field, value in values.items():
            if field in ALLOWED_DIFFERENCES:
                if value.code == 'ok' and _present(value.value):
                    raise ValueError('person_or_personal_property_present')
                continue
            if value.code != 'ok':
                continue
            empty = not _present(value.value) or (source == 'page' and value.value is False)
            if not empty:
                continue
            title = ROW_TITLE if source == 'requests' and field in ROW_FIELDS else prefix + FIELDS[source][field][0]
            titles.add(title)
    titles.update(alias for alias, title in MOCK_ALIASES.items() if title in titles)
    return frozenset(titles)


def _destination(path):
    """data 아래 고정된 두 폴더만 기존 경로 검사로 선택한다."""
    path = Path(path)
    _safe_parts(path)
    absolute = Path(os.path.abspath(path))
    base = Path(os.path.abspath(ROOT / 'data'))
    if absolute.parent != base or absolute.name not in OUTPUT_NAMES.values():
        raise ValueError('invalid_output')
    parent = _select_input(base)
    target = parent / absolute.name
    if target.exists() or target.is_symlink():
        target = _select_input(target)
        if not target.is_dir():
            raise ValueError('invalid_output')
    return target


def _files(folder):
    for child in sorted(folder.iterdir()):
        if child.name in SKIP_NAMES:
            continue
        if child.name == 'ground_truth':
            raise ValueError('invalid_mock')
        selected = _select_input(child)
        if selected.is_dir():
            yield selected
            yield from _files(selected)
        elif selected.is_file():
            yield selected
        else:
            raise ValueError('invalid_mock')


def _prepare(mock_dir, empty_titles, as_of):
    """쓰기 전에 입력을 검증하고 원래 행 바이트와 제외 대상만 보관한다."""
    if 'ground_truth' in Path(mock_dir).parts or Path(mock_dir).name in SKIP_NAMES:
        raise ValueError('invalid_mock')
    source = _select_input(Path(mock_dir))
    cases = json.loads(_select_input(source / 'cases.json').read_text(encoding='utf-8'))
    if (not isinstance(cases, list) or len(cases) != 1 or not isinstance(cases[0], dict)
            or not isinstance(cases[0].get('name'), str)):
        raise ValueError('invalid_mock')
    name = cases[0]['name']
    mock = mock_last_values(source, name, as_of)
    known = {ROW_TITLE}
    for group, fields in FIELDS.items():
        prefix = {'employees': '입사자DB.', 'requests': ROW_TITLE + '.',
                  'page': f'{name}님 온보딩 페이지.'}[group]
        known.update(prefix + suffix for suffix, _ in fields.values())
    known.update(MOCK_ALIASES)
    if not empty_titles <= known:
        raise ValueError('invalid_titles')
    files = tuple(_files(source))
    # 복사 전에 필수 파일과 모든 이벤트를 검증한다. 정답 파일은 열지 않는다.
    for filename in ('events.jsonl', 'checklist.jsonl', 'distractors.jsonl'):
        _select_input(source / filename)
    events = list(_events(source))
    lines = _select_input(source / 'events.jsonl').read_bytes().splitlines(keepends=True)
    if len(events) != len(lines):
        raise ValueError('invalid_mock')
    kept, removed = [], []
    for (event, _), line in zip(events, lines):
        title = event.get('title')
        remove = (event.get('channel') == 'notion' and title in empty_titles
                  and (title != ROW_TITLE or event.get('kind') == 'db_row_created'))
        if remove:
            removed.append(title.rsplit('.', 1)[-1])
        else:
            kept.append(line)
    return source, files, b''.join(kept), Summary(len(removed), tuple(sorted(set(removed)))), name, mock


def _exchange(left, right):
    """기존 비어 있지 않은 폴더도 지원 OS의 단일 시스템 호출로 교체한다."""
    if sys.platform != 'darwin' and not sys.platform.startswith('linux'):
        raise OSError('atomic_directory_exchange_unavailable')
    library = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin':
        function = library.renamex_np
        function.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        arguments = (os.fsencode(left), os.fsencode(right), 2)  # RENAME_SWAP
    elif sys.platform.startswith('linux') and hasattr(library, 'renameat2'):
        function = library.renameat2
        function.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        arguments = (-100, os.fsencode(left), -100, os.fsencode(right), 2)  # RENAME_EXCHANGE
    else:
        raise OSError('atomic_directory_exchange_unavailable')
    function.restype = ctypes.c_int
    if function(*arguments) != 0:
        raise OSError(ctypes.get_errno(), 'atomic_directory_exchange_failed')


def _stage(prepared, target, *, case_fields=None):
    source, files, events, summary, _, _ = prepared
    work = Path(tempfile.mkdtemp(prefix='.e829-', dir=target.parent))
    try:
        for path in files:
            destination = work / path.relative_to(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            if path.is_dir():
                destination.mkdir(exist_ok=True)
            elif path == source / 'events.jsonl':
                destination.write_bytes(events)
            elif path == source / 'cases.json' and case_fields is not None:
                cases = json.loads(path.read_text(encoding='utf-8'))
                cases[0].pop('department', None)
                cases[0].update(case_fields)
                destination.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + '\n',
                                       encoding='utf-8', newline='\n')
            else:
                shutil.copyfile(path, destination)
        return work, target, summary
    except BaseException:
        shutil.rmtree(work)
        raise


def _publish(work, target):
    target = _destination(target)
    if target.exists() and sys.platform == 'win32':
        backup = target.with_name(f'.{target.name}.old')
        # 이전 복구 사본이나 링크를 덮어쓰지 않는다.
        if backup.exists() or backup.is_symlink():
            raise ValueError('backup_already_exists')
        os.replace(target, backup)
        try:
            os.replace(work, target)
            # 후속 게시 실패 시 _rollback이 사용할 이전 내용을 작업 경로에 보존한다.
            # .old 이름은 제거하고 기존 공통 정리 경로에서 사본을 삭제한다.
            os.replace(backup, work)
        except OSError:
            if not work.exists():
                os.replace(target, work)
            os.replace(backup, target)
            raise
    elif target.exists():
        _exchange(work, target)
    else:
        os.replace(work, target)


def build_input(mock_dir, out_dir, empty_titles, as_of) -> Summary:
    """검증·복사를 마친 뒤 입력 폴더 전체를 원자적으로 게시한다."""
    target = _destination(out_dir)
    work, target, summary = _stage(_prepare(mock_dir, empty_titles, as_of), target)
    try:
        _publish(work, target)
        return summary
    finally:
        if work.exists():
            shutil.rmtree(work)


def _rollback(published):
    """게시 역순으로 복구하며, 복구 실패 시 이전 내용이 든 작업 폴더를 남긴다."""
    retained = set()
    for work, target, existed in reversed(published):
        try:
            if existed:
                _publish(_select_input(work), target)
            else:
                os.replace(_destination(target), work)
        except (ValueError, OSError, TypeError, AttributeError):
            retained.add(work)
    return retained


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allowlist', type=Path, required=True)
    parser.add_argument('--mock', type=Path, required=True)
    parser.add_argument('--mock-normal', type=Path, required=True)
    parser.add_argument('--out-summary', type=Path, default=ROOT / 'out/e829')
    parser.add_argument('--as-of', type=date.fromisoformat)
    args = parser.parse_args(argv)
    staged = []
    published = []
    retained = set()
    report_work = None
    try:
        report_dir = _output(args.out_summary)
        report = _output(report_dir / 'summary.json')
        if report.exists() and not report.is_file():
            raise ValueError('invalid_summary')
        allow = ParityAllowlist.model_validate(yaml.load(
            _select_input(args.allowlist).read_text(encoding='utf-8'), Loader=_AllowlistLoader))
        sources = {'primary': args.mock, 'normal': args.mock_normal}
        targets = {slot: _destination(ROOT / 'data' / name) for slot, name in OUTPUT_NAMES.items()}
        day = args.as_of or max(at.astimezone(KST).date() for _, at in _events(args.mock))
        inputs = {slot: _prepare(source, frozenset(), day) for slot, source in sources.items()}
        observation = asyncio.run(probe_live(allow))
        # 두 케이스의 관측과 입력을 모두 검증한 뒤 첫 폴더를 만든다.
        prepared = {}
        case_fields = {}
        for case in allow.cases:
            notion_empty_titles(observation, case, allow)
            source, _, _, _, name, mock = inputs[case.mock]
            if name != case.name:
                raise ValueError('case_mismatch')
            values = dict(observation.values)
            for group in FIELDS:
                key = case.page_id if group == 'page' else group
                observed = values[key] if group == 'page' else values[key][case.name]
                comparable = _mock_fields(mock, group, case.name)
                filtered = {field: value if field in comparable else NotionValue(None, 'mock_missing')
                            for field, value in observed.items()}
                values[key] = filtered if group == 'page' else {**values[key], case.name: filtered}
            empty = notion_empty_titles(replace(observation, values=values), case, allow)
            prepared[case.mock] = _prepare(source, empty, day)
            department = observation.values['employees'][case.name].get('소속')
            case_fields[case.mock] = ({'department': department.value}
                                      if department is not None and department.code == 'ok'
                                      and isinstance(department.value, str) and department.value.strip() else {})
        for slot, data in prepared.items():
            staged.append(_stage(data, targets[slot], case_fields=case_fields[slot]))
        # 요약 작성과 최종 경로 검증까지 끝낸 뒤 입력 폴더 게시를 시작한다.
        report_dir.mkdir(parents=True, exist_ok=True)
        report_work = Path(tempfile.mkdtemp(prefix='.e829-summary-', dir=report_dir))
        staged_report = report_work / 'summary.json'
        _atomic_text(staged_report, json.dumps({slot: asdict(data[3]) for slot, data in prepared.items()},
                                              ensure_ascii=False, indent=2) + '\n')
        report = _output(report)
        if report.exists() and not report.is_file():
            raise ValueError('invalid_summary')
        for work, target, _ in staged:
            existed = target.exists()
            _publish(work, target)
            published.append((work, target, existed))
        os.replace(staged_report, report)
        return 0
    except (ValueError, OSError, TypeError, KeyError, AttributeError, yaml.YAMLError):
        retained = _rollback(published)
        print('notion_replay_input_failed', file=sys.stderr)
        return 2
    finally:
        for work, _, _ in staged:
            if work not in retained and work.exists():
                shutil.rmtree(work, ignore_errors=True)
        if report_work is not None:
            shutil.rmtree(report_work, ignore_errors=True)


if __name__ == '__main__':
    raise SystemExit(main())
