"""E3-01: 기한 표기와 앞 평일 보정을 검증한다."""
import csv
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from recon.deadlines import due_date
from recon.models import Case


@pytest.fixture
def case():
    return Case(
        case_id="synthetic-case", name="가상입사자",
        confirmed_on=date(2025, 2, 3), start_on=date(2025, 2, 18),
        first_office_day=date(2025, 2, 20), career=False, laptop=False,
        leader="가상리더",
    )


@pytest.mark.parametrize(("expr", "expected"), [
    ("confirm+0", date(2025, 2, 3)),
    ("confirm+2", date(2025, 2, 5)),
    ("D-0", date(2025, 2, 18)),
    ("D+0", date(2025, 2, 18)),
    ("D-14", date(2025, 2, 4)),
    ("D+29", date(2025, 3, 19)),
    ("week1_fri", date(2025, 2, 21)),
    ("week3_fri", date(2025, 3, 7)),
    ("first_office_day", date(2025, 2, 20)),
])
def test_due_expressions(case, expr, expected):
    assert due_date(expr, case) == expected


@pytest.mark.parametrize("weekday", range(7))
@pytest.mark.parametrize(("expr", "weeks"), [("week1_fri", 0), ("week3_fri", 2)])
def test_week_is_monday_through_sunday(case, weekday, expr, weeks):
    case.start_on = date(2025, 2, 17) + timedelta(days=weekday)
    assert due_date(expr, case) == date(2025, 2, 21) + timedelta(weeks=weeks)


@pytest.mark.parametrize(("day", "holidays", "expected"), [
    (date(2025, 2, 22), set(), date(2025, 2, 21)),
    (date(2025, 2, 23), set(), date(2025, 2, 21)),
    (date(2025, 2, 21), {date(2025, 2, 21)}, date(2025, 2, 20)),
    (date(2025, 2, 24), {date(2025, 2, 24), date(2025, 2, 21)}, date(2025, 2, 20)),
    (date(2025, 3, 2), {date(2025, 2, 28)}, date(2025, 2, 27)),
    (date(2025, 1, 1), {date(2025, 1, 1)}, date(2024, 12, 31)),
])
@pytest.mark.parametrize("expr", ["confirm+0", "D+0", "first_office_day"])
def test_previous_business_day(case, day, holidays, expected, expr):
    case.confirmed_on = case.start_on = case.first_office_day = day
    assert due_date(expr, case, holidays) == expected


@pytest.mark.parametrize("expr", ["week1_fri", "week3_fri"])
def test_week_friday_holiday_can_precede_start(case, expr):
    case.start_on = date(2025, 2, 21)
    friday = date(2025, 2, 21) if expr == "week1_fri" else date(2025, 3, 7)
    assert due_date(expr, case, {friday}) == friday - timedelta(days=1)


def test_omitted_none_and_empty_holidays_are_equivalent(case):
    case.start_on = date(2025, 2, 23)
    assert due_date("D+0", case) == due_date("D+0", case, None) == due_date("D+0", case, set())
    assert due_date("D+0", case) == date(2025, 2, 21)


@pytest.mark.parametrize("expr", [
    "D+", "D+x", "week2_fri", "", None, date(2025, 2, 3),
    0, [], {}, "confirm-1", "confirm+", "D+-1", "D+1.5",
    " D+0", "D+0\n", "confirm+2suffix",
])
def test_invalid_expression_raises_value_error_with_expression(case, expr):
    with pytest.raises(ValueError) as error:
        due_date(expr, case)
    assert repr(expr) in str(error.value)


def test_repeatable_without_mutating_inputs(case):
    holidays = {date(2025, 2, 21), date(2025, 2, 20)}
    original_case = case.model_dump()
    original_holidays = holidays.copy()
    assert [due_date("week1_fri", case, holidays) for _ in range(3)] == [date(2025, 2, 19)] * 3
    assert case.model_dump() == original_case
    assert holidays == original_holidays


def test_local_datapack_deadlines(case):
    root = Path(__file__).resolve().parents[1]
    cases_path = root / "data/mock/cases.json"
    expected_path = root / "data/ground_truth/chae_daon_2026-11-23.csv"
    if not cases_path.is_file() or not expected_path.is_file():
        pytest.skip("로컬 케이스 파일 또는 정답 CSV 없음")

    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    assert len(cases) == 1, "로컬 비교에는 데이터팩 03의 단일 케이스가 필요함"
    for field in ("confirmed_on", "start_on", "first_office_day"):
        setattr(case, field, date.fromisoformat(cases[0][field]))
    items = yaml.safe_load((root / "rules/evidence_rules.yaml").read_text(encoding="utf-8"))["items"]
    items = [item for item in items if "retro_due" not in item]
    assert len(items) == 54
    with expected_path.open(encoding="utf-8", newline="") as source:
        expected = {row["item_id"]: date.fromisoformat(row["due"]) for row in csv.DictReader(source)}
    # 실패 시에도 로컬 데이터 값을 로그에 출력하지 않는다.
    mismatches = [item["id"] for item in items if due_date(item["due"], case) != expected[item["id"]]]
    assert not mismatches, f"기한 불일치 항목: {mismatches}"
