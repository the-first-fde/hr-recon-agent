"""② 기한 계산. 규칙: docs/02_status_model.md 1절. 백로그: E3-01 · E3-02 (이종은).

완료 기준: 채다온 56개 항목 기한이 데이터팩 03 기한과 모두 같다.
"""
from __future__ import annotations

from datetime import date

from recon.models import Case


def due_date(due_expr: str, case: Case, holidays: set[date] | None = None) -> date:
    """`confirm+2` · `D-14` · `D+29` · `week1_fri` · `week3_fri` · `first_office_day` → 날짜.

    주말 · 공휴일이면 앞 평일로 당긴다.
    """
    raise NotImplementedError("E3-01")


def applies(condition: str | None, case: Case) -> bool:
    """`career` · `laptop` 조건 항목이 케이스에 해당하는지. 아니면 「해당 없음」."""
    raise NotImplementedError("E3-02")
