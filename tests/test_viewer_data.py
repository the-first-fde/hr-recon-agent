"""뷰어 데이터 계층 (ui/viewer_data.py, E7-01). 화면(Streamlit) 없이 돈다."""
import json
from datetime import datetime, timedelta

import pytest

from recon.output import Bundle, Manifest, StatusFile
from ui.viewer_data import (ROOT, SAMPLE_PATH, available_files, digest_items, evidence_rows, filter_items,
                            history_rows, item_rows, load, load_score, options, safe_input_path)


@pytest.fixture(scope="module")
def sample():
    return load(SAMPLE_PATH)


@pytest.fixture(scope="module")
def case(sample):
    return next(iter(sample.days.values())).cases[0]


def test_sample_loads_as_sample(sample):
    assert sample.kind == "sample" and sample.is_sample and sample.runner == "sample"
    assert len(sample.dates) == 1


def test_rows_keep_file_values(case):
    rows = {r["항목"]: r for r in item_rows(case.items)}
    assert rows["ON-38"]["상태"] == "완료"            # 파일 값 그대로 (뷰어가 다시 판정하지 않음)
    assert rows["ON-38"]["불일치"] == "체크 제안"
    assert rows["ON-38"]["체크박스"] == "☐"
    assert rows["ON-24"]["체크박스"] == "☑ 09-02"
    assert rows["ON-38"]["틀린 날"] == "1일" and rows["ON-24"]["틀린 날"] == ""   # 0 은 빈칸 (None 표시 안 함)


def test_filters(case):
    assert [i.item_id for i in filter_items(case.items, only_mismatch=True)] == ["ON-38"]
    assert [i.item_id for i in filter_items(case.items, statuses=["지연"])] == ["ON-07"]
    assert len(filter_items(case.items)) == len(case.items)


def test_digest_puts_mismatch_first(case):
    ids = [i.item_id for i in digest_items(case.items)]
    assert ids[0] == "ON-38"
    assert set(ids) == {i.item_id for i in case.items if i.suggestions}


def test_options_follow_contract_order(case):
    opts = options(case)
    assert opts["status"] == [s for s in ["완료", "늦게 완료", "진행 중", "지연", "예정", "해당 없음"]
                              if s in {i.status for i in case.items}]


def test_evidence_rows(case):
    on38 = next(i for i in case.items if i.item_id == "ON-38")
    rows = evidence_rows(on38)
    assert [r["등급"][0] for r in rows] == ["A", "A"]
    on24 = next(i for i in case.items if i.item_id == "ON-24")   # 막힘 글(B) + 체크박스(H)
    assert [r["등급"][0] for r in evidence_rows(on24)] == ["B", "H"]


def test_bundle_loads_many_days(tmp_path):
    # 샘플을 이틀치 bundle 로 만들어 날짜 넘기기 입력을 흉내 낸다
    day1 = StatusFile.model_validate(json.loads(SAMPLE_PATH.read_text(encoding="utf-8")))
    day0 = day1.model_copy(update={"as_of": day1.as_of - timedelta(days=1)})
    dates = [day0.as_of.date(), day1.as_of.date()]
    manifest = Manifest.model_validate({
        "schema_version": "1.0", "generated_at": datetime.now().astimezone().isoformat(),
        "from": dates[0].isoformat(), "to": dates[1].isoformat(), "at": "18:00",
        "cases": [{"case_id": c.case_id, "name": c.name} for c in day1.cases],
        "dates": [d.isoformat() for d in dates], "runner": "sample", "mapper": None,
        "rules_version": day1.rules_version})
    path = tmp_path / "bundle.json"
    path.write_text(Bundle(manifest=manifest, days={dates[0]: day0, dates[1]: day1})
                    .model_dump_json(by_alias=True), encoding="utf-8")
    src = load(path, allowed=(tmp_path,))
    assert src.kind == "bundle" and src.dates == dates


def test_rejects_paths_outside_allowed_dirs(tmp_path):
    outside = tmp_path / "status.json"
    outside.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="밖의 파일"):
        load(outside)                                          # 기본 허용 폴더(out/ · docs/samples/) 밖
    with pytest.raises(ValueError, match="밖의 파일"):
        safe_input_path(ROOT / "docs" / "samples" / ".." / ".." / "pyproject.json")   # ../ 로 빠져나가기
    with pytest.raises(ValueError, match="JSON"):
        safe_input_path(ROOT / "docs" / "samples" / "status.sample.txt")


def test_sample_path_is_allowed():
    assert safe_input_path(SAMPLE_PATH) == SAMPLE_PATH.resolve()


def test_missing_score_is_none(tmp_path):
    assert load_score(tmp_path / "score.json") is None


def test_available_files_lists_sample_last():
    files = available_files()
    assert SAMPLE_PATH in files and files[-1].parent == SAMPLE_PATH.parent
    assert all(f.name != "freshness.sample.json" for f in files)   # 다른 계약 파일은 상태 화면에 안 뜬다
    for f in files:
        load(f)                                                      # 목록의 모든 파일이 열린다
    assert all(f.suffix == ".json" for f in files)


def test_evidence_and_history_rows_show_ref_and_checkbox(case):
    on38 = next(i for i in case.items if i.item_id == "ON-38")
    assert [r["참조"] for r in evidence_rows(on38)] == [e.ref for e in on38.evidence]   # #4 리뷰: 원본 참조 ID
    last = history_rows(on38)[-1]
    assert (last["불일치"], last["체크박스"]) == ("체크 제안", "☐")


def test_load_score_rejects_outside_dirs(tmp_path):
    outside = tmp_path / "score.json"
    outside.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="밖의 파일"):
        load_score(outside)


def test_evidence_time_is_kst_for_utc_input(case):
    # #98 리뷰: 근거 시각도 KST 로 적는다 (UTC 23:30 → 다음 날 08:30)
    from datetime import datetime, timezone
    item = next(i for i in case.items if i.evidence)
    e = item.evidence[0].model_copy(update={"ts": datetime(2026, 9, 1, 23, 30, tzinfo=timezone.utc)})
    assert evidence_rows(item.model_copy(update={"evidence": [e]}))[0]["시각"] == "09-02 08:30"


def test_available_files_includes_notion_replay_bundles(tmp_path, monkeypatch):
    from ui import viewer_data
    for runner in ('notion-live', 'notion-live-normal'):
        folder = tmp_path / runner
        folder.mkdir()
        (folder / 'bundle.json').write_text('{}', encoding='utf-8')
    monkeypatch.setattr(viewer_data, 'REPLAY_ROOT', tmp_path)
    files = viewer_data.available_files()
    assert [p.parent.name for p in files[:2]] == ['notion-live', 'notion-live-normal']
