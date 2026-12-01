"""② 기한 계산. 규칙: docs/02_status_model.md 1절. 백로그: E3-01 · E3-02 (이종은).

완료 기준: E3-01 54개 항목 기한 일치, retro_due 2개는 E3-08에서 처리한다.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from recon.models import Case

_CAREER_CONDITION = "career"
_LAPTOP_CONDITION = "laptop"


def due_date(due_expr: str, case: Case, holidays: set[date] | None = None) -> date:
    """`confirm+2` · `D-14` · `D+29` · `week1_fri` · `week3_fri` · `first_office_day` → 날짜.

    주말 · 공휴일이면 앞 평일로 당긴다.
    """
    return _previous_business_day(_base_date(due_expr, case), frozenset(holidays or ()))


def _base_date(due_expr: str, case: Case) -> date:
    """표기를 보정 전 기준일로 바꾸고 알 수 없는 표기는 거부한다."""
    if not isinstance(due_expr, str):
        raise ValueError(f"Unknown due expression: {due_expr!r}")
    if match := re.fullmatch(r"confirm\+([0-9]+)", due_expr):
        return case.confirmed_on + timedelta(days=int(match[1]))
    if match := re.fullmatch(r"D([+-])([0-9]+)", due_expr):
        offset = int(match[2]) * (1 if match[1] == "+" else -1)
        return case.start_on + timedelta(days=offset)
    if due_expr in {"week1_fri", "week3_fri"}:
        offset = 4 - case.start_on.weekday()
        if due_expr == "week3_fri":
            offset += 14
        return case.start_on + timedelta(days=offset)
    if due_expr == "first_office_day":
        return case.first_office_day
    raise ValueError(f"Unknown due expression: {due_expr!r}")


def _previous_business_day(day: date, holidays: frozenset[date]) -> date:
    """주말과 공휴일이 이어져도 가장 가까운 앞 평일까지 당긴다."""
    while day.weekday() >= 5 or day in holidays:
        day -= timedelta(days=1)
    return day


def applies(condition: str | None, case: Case) -> bool:
    """`career` · `laptop` 조건 항목이 케이스에 해당하는지. 아니면 「해당 없음」."""
    if condition is None:
        return True
    if not isinstance(condition, str):
        raise ValueError(f"Unknown condition: {condition!r}")
    if condition == _CAREER_CONDITION:
        return case.career
    if condition == _LAPTOP_CONDITION:
        return case.laptop
    raise ValueError(f"Unknown condition: {condition!r}")


def item_due(
    condition: str | None,
    due_expr: str,
    case: Case,
    holidays: set[date] | None = None,
    *,
    retro_due: date | str | None = None,
) -> date | None:
    """불해당은 제외하고 소급 기한 또는 주말 · 공휴일 보정 기한을 돌려준다.

    소급 기한은 담당자가 정한 날이라 주말 · 공휴일 보정을 하지 않는다.
    """
    if not applies(condition, case):
        return None
    if retro_due is not None:
        if isinstance(retro_due, date):
            return retro_due
        if isinstance(retro_due, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", retro_due):
            return date.fromisoformat(retro_due)
        raise ValueError(f"Invalid retro due date: {retro_due!r}")
    return due_date(due_expr, case, holidays)
