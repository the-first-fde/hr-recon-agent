"""최신화 화면 데이터 (E8-07). 화면 없이 ui/freshness_data.py 만 검사한다."""

import json
import shutil
from datetime import date

import pytest

from recon.output import (REFLECTION_STATUSES, RETRO_STATUSES, ReflectionCheck, StatusFile, freshness_path,
                          status_path, write_json)
from ui.freshness_data import (REFLECTION_COLORS, REFLECTION_ORDER, SAMPLE_DIR, available_sources, case_progress,
                               check_text, filter_proposals, load_source, proposal_rows, retro_rows, sort_proposals,
                               timeline, where)
from ui.viewer_data import ROOT

D18, D19, D23 = date(2026, 11, 18), date(2026, 11, 19), date(2026, 11, 23)
STATUS_SAMPLE = ROOT / "docs" / "samples" / "status.sample.json"


@pytest.fixture(scope="module")
def src():
    return load_source(SAMPLE_DIR)


def test_order_and_colors_cover_contract_values():
    assert set(REFLECTION_ORDER) == set(REFLECTION_STATUSES)
    assert set(REFLECTION_STATUSES) | set(RETRO_STATUSES) <= set(REFLECTION_COLORS)


def test_sample_folder_is_listed():
    assert SAMPLE_DIR in available_sources()


def test_sample_folder_loads_three_days(src):
    assert src.dates == [D18, D19, D23] and src.runner == "sample"


def test_rows_keep_file_values(src):
    doc = src.days[D18]
    rows = proposal_rows(doc.proposals)
    assert [r["반영 확인"] for r in rows] == [p.reflection.status for p in doc.proposals]
    wiki = next(r for r in rows if r["위치"].startswith("전사 위키"))
    assert (wiki["변경"], wiki["고칠 사람"]) == ("추가", "경영관리 담당")


def test_where_shows_found_item_after_reflection(src):
    add18 = [where(p) for p in src.days[D18].proposals if p.check.method == "new_item"]
    add19 = [where(p) for p in src.days[D19].proposals if p.check.method == "new_item"]
    assert all("→" not in w for w in add18)                                       # 11-18: 번호 모름
    assert sorted(w.rsplit("→ ", 1)[1] for w in add19) == ["ON-30", "ON-32"]     # 11-19: 원본에서 찾음


def test_sort_puts_open_items_first_and_filters(src):
    doc = src.days[D19]
    ordered = sort_proposals(doc.proposals)
    assert ordered[0].target.doc_id == "wiki-security"                           # 남음이 맨 위
    assert [p.target.doc_id for p in filter_proposals(doc.proposals, reflection=["남음"])] == ["wiki-security"]
    assert filter_proposals(doc.proposals, judgement=["확인 필요"]) == []
    assert filter_proposals(doc.proposals) == doc.proposals


def test_retro_rows_before_and_after(src):
    before = retro_rows(src.days[D18].proposals)
    assert {(r["항목"], r["체크리스트 반영"], r["기한"]) for r in before} == {("(새 항목, 번호 전)", "확인 필요", "미정")}
    assert all(r["이유"] for r in before)                                      # 확인 필요 이유를 그대로 보여 준다
    after = retro_rows(src.days[D19].proposals, {("E-15", "ON-32"): "진행 중 · 기한 11-25"})
    assert [(r["항목"], r["체크리스트 반영"], r["진행 (온보딩 상태)"]) for r in after] == [
        ("ON-30", "반영됨", ""), ("ON-32", "반영됨", "진행 중 · 기한 11-25")]


_EMPTY = {"item_id": None, "expect_present": None, "keywords": [], "fields": {}, "version": None, "text": None}


@pytest.mark.parametrize("check, expected", [
    ({"method": "item_presence", "item_id": "ON-30", "expect_present": False}, "ON-30 항목이 없어야 함"),
    ({"method": "new_item", "keywords": ["보안 수칙", "회신"]}, "제목에 「보안 수칙」 · 「회신」"),
    ({"method": "field_values", "item_id": "ON-46", "fields": {"담당": "인사"}}, "ON-46 「담당」= 인사"),
    ({"method": "field_contains", "item_id": "ON-24", "fields": {"비고": "권한"}}, "ON-24 「비고」에 「권한」 포함"),
    ({"method": "template_version", "version": "v3.2"}, "양식 판이 v3.2"),
    ({"method": "text", "text": "문장"}, "문서에 「문장」 포함"),
])
def test_check_text(check, expected):
    assert expected in check_text(ReflectionCheck.model_validate(_EMPTY | check))


def test_timeline_shows_only_changes(src):
    pid = next(p.proposal_id for p in src.days[D18].proposals if p.target.item_id == "ON-24")
    assert [(r["날짜"], r["반영 확인"]) for r in timeline(src, pid)] == [("11-18", "남음"), ("11-19", "반영됨")]
    wiki = next(p.proposal_id for p in src.days[D18].proposals if p.target.doc_id == "wiki-security")
    assert [r["반영 확인"] for r in timeline(src, wiki)] == ["남음"]


def test_case_progress_reads_status_of_same_day(tmp_path):
    # 판정기 폴더에 같은 날 status.json 이 있으면 그 항목 상태를 그대로 옮긴다 (판정하지 않음)
    run_dir = tmp_path / "pipeline"
    path = freshness_path(D18, run_dir)
    path.parent.mkdir(parents=True)
    shutil.copy(freshness_path(D18, SAMPLE_DIR), path)
    raw = json.loads(STATUS_SAMPLE.read_text(encoding="utf-8"))
    raw["as_of"] = "2026-11-18T18:00:00+09:00"              # 같은 날 status.json 으로 옮겨 둔다
    status = StatusFile.model_validate(raw)
    write_json(status, status_path(D18, run_dir))

    src = load_source(run_dir, allowed=(tmp_path,))
    progress = case_progress(src, D18, allowed=(tmp_path,))
    item = status.cases[0].items[0]
    assert progress[(status.cases[0].case_id, item.item_id)].startswith(item.status)
    assert case_progress(src, D19, allowed=(tmp_path,)) == {}       # 그날 status.json 이 없으면 비움
    assert case_progress(load_source(SAMPLE_DIR), D19) == {}       # 샘플 폴더에는 status.json 이 없다


def test_folder_date_must_match_as_of(tmp_path):
    run_dir = tmp_path / "pipeline"
    path = freshness_path(date(2026, 11, 20), run_dir)              # 파일은 11-19 기준
    path.parent.mkdir(parents=True)
    shutil.copy(freshness_path(D19, SAMPLE_DIR), path)
    with pytest.raises(ValueError, match="as_of"):
        load_source(run_dir, allowed=(tmp_path,))


def test_rejects_outside_allowed_dirs(tmp_path):
    path = tmp_path / "freshness.json"
    shutil.copy(freshness_path(D19, SAMPLE_DIR), path)
    with pytest.raises(ValueError, match="허용된 폴더"):
        load_source(path)
