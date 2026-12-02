"""최신화 화면 데이터 (E8-07). 화면 없이 ui/freshness_data.py 만 검사한다."""

import json
import os
import shutil
from datetime import date, datetime, timezone

import pytest

from recon.output import (REFLECTION_STATUSES, RETRO_STATUSES, ReflectionCheck, StatusFile, freshness_path,
                          status_path, write_json)
from ui.freshness_data import (retro_units, REFLECTION_COLORS, REFLECTION_ORDER, SAMPLE_DIR, available_sources, case_progress,
                               check_text, day_headline, day_label, draft_copy_label, filter_proposals, load_source, proposal_rows,
                               retro_rows, signal_label, sort_proposals, timeline, where)
from ui.viewer_data import ROOT, source_signature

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
    rule = next(r for r in rows if r["위치"].startswith("노션 규정 페이지"))     # 체크리스트 밖 문서도 같은 표
    assert (rule["변경"], rule["고칠 사람"], rule["판정"]) == ("추가", "경영관리팀", "확인 필요")


def test_where_shows_found_item_after_reflection(src):
    add18 = [where(p) for p in src.days[D18].proposals if p.check.method == "new_item"]
    add19 = [where(p) for p in src.days[D19].proposals if p.check.method == "new_item"]
    assert all("→" not in w for w in add18)                                       # 11-18: 번호 모름
    assert sorted(w.rsplit("→ ", 1)[1] for w in add19) == ["ON-30", "ON-32"]     # 11-19: 원본에서 찾음


def test_sort_puts_open_items_first_and_filters(src):
    doc = src.days[D19]
    ordered = sort_proposals(doc.proposals)
    unsure = ["onboarding-page-template", "security-training-page"]
    assert [p.target.doc_id for p in ordered[:2]] == unsure                     # 확인 필요가 맨 위
    assert {p.reflection.status for p in ordered[2:]} == {"반영됨"}
    assert [p.target.doc_id for p in filter_proposals(doc.proposals, reflection=["확인 필요"])] == unsure
    assert [p.target.doc_id for p in filter_proposals(doc.proposals, judgement=["확인 필요"])] == unsure
    assert filter_proposals(doc.proposals, reflection=["남음"]) == []
    assert filter_proposals(doc.proposals) == doc.proposals


def test_retro_rows_before_and_after(src):
    before = retro_rows(src.days[D18].proposals)
    assert {(r["항목"], r["체크리스트 반영"], r["기한"]) for r in before} == {("(새 항목, 번호 전)", "확인 필요", "미정")}
    assert all(r["이유"] for r in before)                                      # 확인 필요 이유를 그대로 보여 준다
    after = retro_rows(src.days[D19].proposals, {("E-15", "ON-32"): "진행 중 · 기한 11-25"})
    assert [(r["입사자"], r["항목"], r["체크리스트 반영"], r["진행 (온보딩 상태)"]) for r in after] == [
        ("채다온 (E-15)", "ON-30", "반영됨", ""), ("채다온 (E-15)", "ON-32", "반영됨", "진행 중 · 기한 11-25"),
        ("하윤슬 (S-01)", "ON-30", "반영됨", ""), ("하윤슬 (S-01)", "ON-32", "반영됨", "")]   # 진행은 케이스별로만 붙는다
    assert (retro_units(before), retro_units(after), retro_units([])) == ("2명 · 4건", "2명 · 4건", "0명 · 0건")   # 새 항목 제안 2개 × 2명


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
    rule = next(p.proposal_id for p in src.days[D18].proposals if p.target.doc_id == "security-training-page")
    assert [r["반영 확인"] for r in timeline(src, rule)] == ["확인 필요"]        # 사흘 내내 같으면 한 줄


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


def _run_with_status(tmp_path, as_of="2026-11-18T18:00:00+09:00", runner="sample"):
    """판정기 폴더 하나: 11-18 freshness.json(샘플, 18:00 · sample) + 같은 폴더 11-18 status.json(값을 바꿔 넣음)."""
    run_dir = tmp_path / "pipeline"
    path = freshness_path(D18, run_dir)
    path.parent.mkdir(parents=True)
    shutil.copy(freshness_path(D18, SAMPLE_DIR), path)
    raw = json.loads(STATUS_SAMPLE.read_text(encoding="utf-8")) | {"as_of": as_of, "runner": runner}
    write_json(StatusFile.model_validate(raw), status_path(D18, run_dir))
    return load_source(run_dir, allowed=(tmp_path,))


@pytest.mark.parametrize("as_of, runner", [
    ("2026-09-03T18:00:00+09:00", "sample"),       # 다른 날 상태 파일을 11-18 폴더에 넣음 (#57 리뷰)
    ("2026-11-18T09:00:00+09:00", "sample"),       # 같은 날이지만 다른 실행 (기준 시각이 다름)
    ("2026-11-18T18:00:00+09:00", "baseline"),     # 같은 시각이지만 다른 판정기
])
def test_case_progress_refuses_status_of_other_run(tmp_path, as_of, runner):
    src = _run_with_status(tmp_path, as_of, runner)
    with pytest.raises(ValueError, match="다른 실행"):
        case_progress(src, D18, allowed=(tmp_path,))


def test_case_progress_accepts_same_instant_in_other_offset(tmp_path):
    src = _run_with_status(tmp_path, "2026-11-18T09:00:00+00:00")      # = 11-18 18:00 KST
    assert case_progress(src, D18, allowed=(tmp_path,))


def test_case_progress_raises_on_broken_status(tmp_path):
    # 화면은 이 예외를 받아 「진행」 칸만 비운다 (freshness_page). 목록 · 상세는 그대로 보인다
    src = _run_with_status(tmp_path)
    status_path(D18, src.path).write_text("{ 깨진 파일", encoding="utf-8")
    with pytest.raises(ValueError):          # json 오류 · 계약 검증 오류 모두 ValueError 계열
        case_progress(src, D18, allowed=(tmp_path,))


def test_folder_uses_kst_date_of_as_of(tmp_path):
    # as_of 가 UTC 로 적혀 있어도 폴더 이름(KST 날짜)과 맞춘다 (recon.clock.kst_date)
    run_dir = tmp_path / "pipeline"
    path = freshness_path(D19, run_dir)
    path.parent.mkdir(parents=True)
    raw = json.loads(freshness_path(D19, SAMPLE_DIR).read_text(encoding="utf-8"))
    raw["as_of"] = "2026-11-18T15:00:00+00:00"     # = 11-19 00:00 KST
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    assert load_source(run_dir, allowed=(tmp_path,)).dates == [D19]


def test_signature_changes_on_delete_and_same_time_replace(tmp_path):
    run_dir = tmp_path / "pipeline"
    for day in (D18, D19, D23):
        freshness_path(day, run_dir).parent.mkdir(parents=True)
        shutil.copy(freshness_path(day, SAMPLE_DIR), freshness_path(day, run_dir))
    first = source_signature(run_dir)
    assert [name for name, _, _ in first] == [f"{d}/freshness.json" for d in ("2026-11-18", "2026-11-19", "2026-11-23")]

    freshness_path(D18, run_dir).unlink()                     # 가장 오래된 날 삭제: 최댓값 수정 시각은 그대로다
    assert source_signature(run_dir) != first

    f23 = freshness_path(D23, run_dir)
    before = source_signature(run_dir)
    stat = f23.stat()
    f23.write_bytes(freshness_path(D19, SAMPLE_DIR).read_bytes() + b" ")   # 다른 내용으로 바꿔 넣고 시각은 되돌림
    os.utime(f23, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert source_signature(run_dir) != before


def test_signature_of_single_file(tmp_path):
    path = tmp_path / "status.json"
    path.write_text("{}", encoding="utf-8")
    (name, _, size), = source_signature(path)
    assert (name, size) == ("status.json", 2)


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


def test_folder_with_mixed_runners_is_rejected(tmp_path):
    # 날짜별 runner 가 섞이면(앞 날짜는 sample, 마지막 날은 pipeline) 열지 않는다. 엔진 결과로 보이지 않게 (#87 리뷰)
    run_dir = tmp_path / "pipeline"
    for day in (D18, D19):
        freshness_path(day, run_dir).parent.mkdir(parents=True)
        shutil.copy(freshness_path(day, SAMPLE_DIR), freshness_path(day, run_dir))
    raw = json.loads(freshness_path(D23, SAMPLE_DIR).read_text(encoding="utf-8")) | {"runner": "pipeline"}
    freshness_path(D23, run_dir).parent.mkdir(parents=True)
    freshness_path(D23, run_dir).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="판정기가 섞여"):
        load_source(run_dir, allowed=(tmp_path,))
    freshness_path(D23, run_dir).unlink()                      # 같은 runner 만 남으면 연다
    assert load_source(run_dir, allowed=(tmp_path,)).runner == "sample"


def test_day_label_has_korean_weekday():
    assert day_label(D18) == "11-18 (수)"
    assert day_label(D19) == "11-19 (목)"


def test_day_headline_uses_file_values_only(src):
    for d in (D18, D19, D23):
        doc = src.days[d]
        line = day_headline(doc)
        assert line.startswith(day_label(d))
        assert f"누적 변경 신호 {len(doc.signals)}건" in line
        assert f"고칠 곳 {len(doc.proposals)}곳" in line
        assert f"반영됨 {doc.summary.reflection['반영됨']}곳" in line


def test_headline_and_signal_time_are_kst_even_for_utc_input(src):
    # #98 리뷰: 파일 시각이 UTC 여도 화면은 KST 날짜 · 시각 (#62 기준). 11-18 18:00 UTC = 11-19 03:00 KST
    doc = src.days[D18]
    utc = datetime(2026, 11, 18, 18, 0, tzinfo=timezone.utc)
    assert day_headline(doc.model_copy(update={"as_of": utc})).startswith("11-19 (목) 03:00 기준")
    signal = doc.signals[0].model_copy(update={"ts": utc})
    assert signal_label(signal).startswith("11-19 03:00")


def test_draft_copy_label_by_reflection_status(src):
    # #98 리뷰: 끝난 초안(반영됨 · 반영하지 않음)은 붙여 넣기 안내가 아니라 이력으로 보인다
    p = next(p for p in src.days[D18].proposals if p.proposed)
    for status, expect in (("남음", "초안 복사"), ("확인 필요", "초안 복사"),
                           ("반영됨", "제안 당시 초안 (이력 — 반영됨"),
                           ("반영하지 않음", "제안 당시 초안 (이력 — 반영하지 않음")):
        q = p.model_copy(update={"reflection": p.reflection.model_copy(update={"status": status})})
        assert draft_copy_label(q).startswith(expect)
    assert draft_copy_label(p.model_copy(update={"proposed": None})) is None
