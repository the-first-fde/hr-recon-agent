"""E3-02: 조건부 적용 여부와 해당 항목의 기한을 검증한다."""
from datetime import date
from pathlib import Path

import pytest
import yaml

from recon import deadlines
from recon.models import Case


@pytest.fixture
def case():
    return Case(
        case_id="synthetic-case", name="가상입사자",
        confirmed_on=date(2025, 2, 3), start_on=date(2025, 2, 18),
        first_office_day=date(2025, 2, 20), career=False, laptop=False,
        leader="가상리더",
    )


@pytest.mark.parametrize("career", [False, True])
@pytest.mark.parametrize("laptop", [False, True])
@pytest.mark.parametrize("condition", [None, "career", "laptop"])
def test_applies_for_all_case_flags(case, career, laptop, condition):
    case.career, case.laptop = career, laptop
    expected = {None: True, "career": career, "laptop": laptop}[condition]
    assert deadlines.applies(condition, case) is expected


@pytest.mark.parametrize("condition", [
    "", "Career", "LAPTOP", "경력", "remote", " career", "laptop\n",
    1, True, False, 0, 1.5, [], {}, ["career"],
])
def test_unknown_condition_raises_value_error_with_value(case, condition):
    with pytest.raises(ValueError) as error:
        deadlines.applies(condition, case)
    assert repr(condition) in str(error.value)


@pytest.mark.parametrize("condition", ["career", "laptop"])
def test_inapplicable_item_skips_due_expression(case, condition, monkeypatch):
    def unexpected_due_date(*args, **kwargs):
        pytest.fail("불해당 항목의 기한을 해석하면 안 됨")

    monkeypatch.setattr(deadlines, "due_date", unexpected_due_date)
    assert deadlines.item_due(condition, "invalid-due", case) is None


@pytest.mark.parametrize("condition", [None, "career", "laptop"])
@pytest.mark.parametrize("holidays", [None, set(), {date(2025, 2, 21)}])
def test_applicable_item_uses_due_date(case, condition, holidays):
    case.career = case.laptop = True
    # D+5는 일요일이며, 금요일이 공휴일이면 목요일로 당겨진다.
    expected = date(2025, 2, 20) if holidays else date(2025, 2, 21)
    assert deadlines.item_due(condition, "D+5", case, holidays) == expected
    assert deadlines.item_due(condition, "D+5", case, holidays) == deadlines.due_date(
        "D+5", case, holidays,
    )


@pytest.mark.parametrize("condition", [None, "career", "laptop"])
def test_applicable_item_rejects_invalid_due_expression(case, condition):
    case.career = case.laptop = True
    with pytest.raises(ValueError, match="invalid-due"):
        deadlines.item_due(condition, "invalid-due", case)


def test_item_due_rejects_unknown_condition_before_due_expression(case):
    with pytest.raises(ValueError, match="remote"):
        deadlines.item_due("remote", "invalid-due", case)


@pytest.mark.parametrize("applicable", [False, True])
@pytest.mark.parametrize("condition", [None, "career", "laptop"])
def test_repeatable_without_mutating_inputs(case, applicable, condition):
    case.career = case.laptop = applicable
    holidays = {date(2025, 2, 21), date(2025, 2, 20)}
    original_case = case.model_dump()
    original_holidays = holidays.copy()
    expected_applies = condition is None or applicable
    expected_due = date(2025, 2, 19) if expected_applies else None
    for _ in range(3):
        assert deadlines.applies(condition, case) is expected_applies
        assert deadlines.item_due(condition, "week1_fri", case, holidays) == expected_due
    assert case.model_dump() == original_case
    assert holidays == original_holidays


@pytest.mark.parametrize("career", [False, True])
@pytest.mark.parametrize("laptop", [False, True])
def test_all_yaml_item_conditions(case, career, laptop):
    case.career, case.laptop = career, laptop
    rules = Path(__file__).resolve().parents[1] / "rules" / "evidence_rules.yaml"
    items = yaml.safe_load(rules.read_text(encoding="utf-8"))["items"]
    assert len(items) == 56
    expected = {None: True, "career": career, "laptop": laptop}
    for item in items:
        assert deadlines.applies(item["condition"], case) is expected[item["condition"]]


@pytest.mark.parametrize("condition", ["career", "laptop"])
@pytest.mark.parametrize("retro_due", ["invalid", 123, [], {}])
def test_inapplicable_item_skips_invalid_retro_due(case, condition, retro_due):
    assert deadlines.item_due(condition, "invalid", case, retro_due=retro_due) is None


@pytest.mark.parametrize("condition", [None, "career", "laptop"])
@pytest.mark.parametrize("retro_due", [date(2025, 2, 23), "2025-02-23"])
def test_retro_due_overrides_invalid_due_without_business_day_adjustment(
    case, condition, retro_due,
):
    case.career = case.laptop = True
    holidays = {date(2025, 2, 23)}
    assert deadlines.item_due(
        condition, "invalid", case, holidays, retro_due=retro_due,
    ) == date(2025, 2, 23)


@pytest.mark.parametrize("retro_due", [
    123, True, False, 0, 1.5, [], {}, "", "11-25", "2025-02-30",
    "2025-02-23T00:00:00", "20250223", "2025-W08-7",
])
def test_invalid_retro_due_raises_value_error(case, retro_due):
    with pytest.raises(ValueError):
        deadlines.item_due(None, "D+0", case, retro_due=retro_due)


@pytest.mark.parametrize("holidays", [None, set(), {date(2025, 2, 21)}])
def test_explicit_none_retro_due_uses_regular_due(case, holidays):
    assert deadlines.item_due(None, "D+5", case, holidays, retro_due=None) == (
        deadlines.due_date("D+5", case, holidays)
    )
