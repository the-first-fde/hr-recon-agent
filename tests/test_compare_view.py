"""E7-06: 시연 모드 비교 화면의 데이터 계층 (ui/compare_data.py: 항목 비교 · 체크박스 vs 파파라치 · 증거 · 확인 요청) · 색칸 글자색. 화면 없이, 공개 샘플로 돈다."""
from datetime import date, datetime, timezone

import pytest

from recon.output import StatusFile, status_path
from ui.compare_data import (HIDDEN_BY_CHECKBOX, TRAIL_COLUMNS, Run, as_of_label, ask_drafts, available_runs,
                             checkbox_gap_rows, common_dates, compare_rows, condition_label, condition_problems,
                             filled_columns, find_item, first_case, load_run, trail_rows)
from ui.freshness_data import day_label
from ui.viewer_data import SAMPLE_PATH, STATUS_COLORS, cell_css, checkbox_label, kst

DAY = date(2026, 9, 3)


@pytest.fixture(scope="module")
def sample() -> StatusFile:
    return StatusFile.model_validate_json(SAMPLE_PATH.read_text(encoding="utf-8"))


def _normal(sample: StatusFile) -> StatusFile:
    """메모리에서만 쓰는 비교용 사본: 이름과 ON-07 상태만 바꾼다 (지연 → 예정)."""
    case = sample.cases[0]
    items = [i.model_copy(update={"status": "예정", "mismatch": []}) if i.item_id == "ON-07" else i
             for i in case.items]
    other = case.model_copy(update={"case_id": "S-01", "name": "하윤슬", "items": items})
    return sample.model_copy(update={"cases": [other]})


def _renamed(sample: StatusFile) -> StatusFile:
    """파일로 쓸 사본: 이름 · ID 만 바꾼다 (상태를 바꾸면 history 와 어긋나 계약 검증에 걸린다)."""
    case = sample.cases[0].model_copy(update={"case_id": "S-01", "name": "하윤슬"})
    return sample.model_copy(update={"cases": [case]})


def _write(run_dir, doc: StatusFile, day: date = DAY):
    path = status_path(day, run_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc.model_dump_json(), encoding="utf-8")


def test_load_runs_and_common_dates(tmp_path, sample):
    left, right = tmp_path / "pipeline", tmp_path / "normal"
    _write(left, sample)
    _write(right, _renamed(sample))
    later = sample.model_copy(update={"as_of": datetime(2026, 9, 4, 9, 0, tzinfo=timezone.utc)})   # KST 09-04 18:00
    _write(left, later, date(2026, 9, 4))
    runs = [load_run(label, path, allowed=(tmp_path,)) for label, path in available_runs(
        (("데이터팩", left), ("정상", right), ("없음", tmp_path / "absent")))]
    assert [r.label for r in runs] == ["데이터팩", "정상"]
    assert runs[0].dates == [DAY, date(2026, 9, 4)]
    assert common_dates(runs) == [DAY]
    assert first_case(runs[1].days[DAY]).name == "하윤슬"
    assert common_dates([]) == []


def test_folder_date_must_match_as_of(tmp_path, sample):
    _write(tmp_path / "run", sample, date(2026, 9, 5))
    with pytest.raises(ValueError, match="폴더 날짜"):
        load_run("x", tmp_path / "run", allowed=(tmp_path,))
    with pytest.raises(ValueError, match="없습니다"):
        load_run("x", tmp_path / "empty", allowed=(tmp_path,))


def test_load_refuses_files_outside_allowed(tmp_path, sample):
    _write(tmp_path / "run", sample)
    with pytest.raises(ValueError, match="허용된 폴더"):
        load_run("x", tmp_path / "run", allowed=(tmp_path / "elsewhere",))


def test_compare_rows_keep_file_values_and_filter(sample):
    left, right = first_case(sample), first_case(_normal(sample))
    rows = compare_rows(left, right)
    assert len(rows) == len(left.items)
    on07 = next(r for r in rows if r["항목"] == "ON-07")
    assert (on07["채다온 상태"], on07["하윤슬 상태"]) == ("지연", "예정")      # 파일 값 그대로
    assert list(on07)[:3] == ["항목", "채다온 상태", "하윤슬 상태"]          # 상태 칸이 앞
    different = compare_rows(left, right, only_different=True)
    assert [r["항목"] for r in different] == ["ON-07"]


def test_compare_rows_mark_items_missing_on_one_side(sample):
    left = first_case(sample)
    right = left.model_copy(update={"name": "하윤슬", "items": left.items[1:]})
    row = compare_rows(left, right, only_different=True)[0]
    assert row["항목"] == left.items[0].item_id and row["하윤슬 상태"] == "-" and row["하윤슬 불일치"] == ""


def test_first_case_is_lowest_id_or_none(sample):
    assert first_case(sample).case_id == "E-15"
    assert first_case(sample.model_copy(update={"cases": []})) is None


def test_as_of_label_is_kst(sample):
    assert as_of_label(sample) == f"{day_label(DAY)} 18:00 기준"
    utc = sample.model_copy(update={"as_of": datetime(2026, 9, 3, 9, 0, tzinfo=timezone.utc)})
    assert as_of_label(utc) == "09-03 (목) 18:00 기준"


def test_filled_columns_drop_only_all_blank():
    rows = [{"항목": "ON-07", "A 상태": "지연", "A 불일치": "", "B 불일치": ""},
            {"항목": "ON-30", "A 상태": "예정", "A 불일치": "막힘 신호", "B 불일치": ""}]
    assert filled_columns(rows) == ["항목", "A 상태", "A 불일치"]           # 순서 유지, 전부 빈 열만 뺀다
    assert filled_columns([]) == []


def test_cell_css_sets_text_color_only_for_known_values():
    assert cell_css("지연", STATUS_COLORS) == f"background-color: {STATUS_COLORS['지연']}; color: #1f2328"
    assert cell_css("-", STATUS_COLORS) == "" and cell_css(3, STATUS_COLORS) == ""


def test_run_dates_sorted():
    assert Run("x", SAMPLE_PATH, {date(2026, 9, 4): None, DAY: None}).dates == [DAY, date(2026, 9, 4)]


def test_checkbox_gap_rows_keep_only_what_checkbox_hides(sample):
    case = first_case(sample)
    rows = checkbox_gap_rows(case)
    expected = [i.item_id for i in case.items if i.status in HIDDEN_BY_CHECKBOX or i.mismatch]
    assert rows and [r["항목"] for r in rows] == expected
    on07 = next(r for r in rows if r["항목"] == "ON-07")
    item = find_item(case, "ON-07")
    assert (on07["체크박스"], on07["파파라치"]) == (checkbox_label(item), item.status)    # 파일 값 그대로
    calm = case.model_copy(update={"items": [i for i in case.items if i.item_id not in expected]})
    assert checkbox_gap_rows(calm) == []


def test_trail_rows_follow_evidence_order(sample):
    item = next(i for i in first_case(sample).items if i.evidence)
    rows = trail_rows(item)
    assert [r["참조"] for r in rows] == [e.ref for e in item.evidence]
    assert list(rows[0]) == list(TRAIL_COLUMNS)
    assert find_item(first_case(sample), "ON-99") is None


def test_ask_drafts_copy_engine_text_and_refs(sample):
    case = first_case(sample)
    drafts = ask_drafts(case)
    pairs = [(i, s) for i in case.items for s in i.suggestions]
    assert len(drafts) == len(pairs) > 0
    for d, (i, s) in zip(drafts, pairs):
        assert d["body"] == s.text and d["template"] == s.template      # 화면이 문장을 만들지 않는다
        assert d["to"] == (s.target or i.owner) and d["refs"] == [e.ref for e in i.evidence]
    quiet = case.model_copy(update={"items": [i.model_copy(update={"suggestions": []}) for i in case.items]})
    assert ask_drafts(quiet) == []


def test_ask_draft_body_is_text_even_with_template_id(sample):
    """#105 리뷰: template 은 템플릿 ID. 채워져 있어도 본문은 엔진 text 그대로."""
    case = first_case(sample)
    item = next(i for i in case.items if i.suggestions)
    sug = item.suggestions[0].model_copy(update={"template": "ask_gamu_door_access"})
    one = case.model_copy(update={"items": [item.model_copy(update={"suggestions": [sug]})]})
    draft, = ask_drafts(one)
    assert draft["body"] == sug.text and draft["template"] == "ask_gamu_door_access"


def _pipeline(sample: StatusFile) -> StatusFile:
    return sample.model_copy(update={"runner": "pipeline"})


def test_condition_problems_pass_only_same_moment_runner_rules(sample):
    left, right = _pipeline(sample), _pipeline(_renamed(sample))
    assert condition_problems([("A", left), ("B", right)]) == []
    assert condition_label(left) == f"{as_of_label(left)} · 엔진 결과 · 규칙 {left.rules_version}"


@pytest.mark.parametrize("change, expected", [
    ({"as_of": datetime(2026, 9, 3, 0, 0, tzinfo=timezone.utc)}, "기준 시각"),     # 같은 날 KST 09:00 (--at 09:00)
    ({"runner": "baseline"}, "판정기"),                                             # --runner baseline
    ({"rules_version": "other"}, "규칙 판"),
])
def test_condition_problems_catch_same_date_different_conditions(sample, change, expected):
    """#105 리뷰: 폴더 날짜는 같아도 시각 · 판정기 · 규칙이 다르면 같은 조건으로 보이지 않는다."""
    left = _pipeline(sample)
    right = _pipeline(_renamed(sample)).model_copy(update=change)
    assert kst(right.as_of).date() == kst(left.as_of).date()
    problems = condition_problems([("A", left), ("B", right)])
    assert len(problems) == 1 and expected in problems[0]


@pytest.mark.parametrize("page", ["app.py", "compare_page.py", "status_page.py", "freshness_page.py"])
def test_ui_pages_compile(page):
    """화면 파일은 테스트가 import 하지 않아 문법 오류를 못 잡는다 — 컴파일만 확인한다 (Streamlit 실행 없이)."""
    path = SAMPLE_PATH.parents[2] / "ui" / page
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
