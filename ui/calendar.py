"""E8-34: 응답 날짜 목록만 고르는 공용 월 달력. 판정/파일/네트워크 접근 없음."""
from __future__ import annotations

from datetime import date, timedelta
from hashlib import sha256
from typing import Iterable


WEEKDAYS = ('월', '화', '수', '목', '금', '토', '일')


def _month(day: date, offset: int = 0) -> date:
    index = day.year * 12 + day.month - 1 + offset
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


def _select(state, key: str, day: date) -> None:
    state[key] = day


def choose_day(widget, dates: Iterable[date], *, key: str,
               snapshots: Iterable[date] = ()) -> date:
    """기본 위젯으로 날짜를 고른다. 선택 날짜/표시 월은 세션 상태에만 저장한다.

    목록이 바뀌어 선택 날짜가 사라지면 가장 최근 날짜와 그 달로 돌아간다.
    달을 넘겨도 선택 날짜는 유지한다. snapshots는 표시용 점에만 사용한다.
    """
    allowed = frozenset(dates)
    if not allowed:
        raise ValueError('고를 수 있는 날짜가 없습니다.')
    latest = max(allowed)
    first_month, last_month = _month(min(allowed)), _month(latest)
    day_key, month_key = f'{key}:day', f'{key}:month'
    state = widget.session_state
    if state.get(day_key) not in allowed:
        state[day_key], state[month_key] = latest, last_month
    visible = state.get(month_key)
    if not isinstance(visible, date) or not first_month <= visible <= last_month:
        state[month_key] = _month(state[day_key])
    visible = _month(state[month_key])
    dots = frozenset(snapshots)

    scope = 'calendar-' + sha256(key.encode('utf-8')).hexdigest()[:12]
    grid_scope = f'{scope}-days'
    with widget.container(key=scope):
        widget.markdown(f"""<style>
.st-key-{grid_scope} [data-testid="stButton"] button {{
    min-width: 0; width: 100%; padding: 0.15rem 0; min-height: 2rem;
}}
.st-key-{grid_scope} [data-testid="stButton"] button p {{
    font-size: 0.75rem; line-height: 1.2; white-space: nowrap; color: inherit;
}}
</style>""", unsafe_allow_html=True)
        widget.caption('날짜' + (' · 점은 스냅샷 관측일' if dots else ''))
        previous, title, following = widget.columns([1, 3, 1])
        previous.button('◀', key=f'{key}:previous', disabled=visible <= first_month,
                        on_click=_select, args=(state, month_key, _month(visible, -1))
                        if visible > first_month else (state, month_key, visible))
        title.markdown(f'{visible.year}년 {visible.month}월')
        following.button('▶', key=f'{key}:next', disabled=visible >= last_month,
                         on_click=_select, args=(state, month_key, _month(visible, 1))
                         if visible < last_month else (state, month_key, visible))
        with widget.container(key=grid_scope):
            for column, weekday in zip(widget.columns(7, gap=None), WEEKDAYS):
                column.markdown(weekday)

            # 월요일부터 7칸씩 그린다. 달 바깥 칸은 빈 자리로 둔다.
            start = visible - timedelta(days=visible.weekday())
            week = start
            while True:
                for column, offset in zip(widget.columns(7, gap=None), range(7)):
                    day = week + timedelta(days=offset)
                    inside = day.month == visible.month and day.year == visible.year
                    if not inside:
                        column.empty()
                        continue
                    label = str(day.day) + (' ·' if day in dots else '')
                    column.button(label, key=f'{key}:date:{day.isoformat()}', help=day.isoformat(), width='stretch',
                                  disabled=day not in allowed,
                                  type='primary' if day == state[day_key] and inside else 'secondary',
                                  on_click=_select, args=(state, day_key, day))
                week += timedelta(days=7)
                if week.month != visible.month or week.year != visible.year:
                    break
        widget.caption(f"선택: {state[day_key]:%Y-%m-%d}")
    return state[day_key]
