"""시연 모드 전용: 정상 케이스와 비교 화면 (Streamlit 페이지). 백로그: E7-06 (박정현) · ADR-005.

    python scripts/build_normal_case.py
    python -m eval.replay --mock data/mock_normal --out out/replay/normal     # 하윤슬 (E1-06)
    python -m eval.replay                                                     # 채다온 (out/replay/pipeline)
    streamlit run ui/app.py      # 사이드바 「시연 모드」를 켜면 메뉴에 「시연 · 정상과 비교」가 생긴다

같은 날 같은 기준 시각 · 엔진 결과 · 규칙 판인지 확인한 뒤 두 입사자의 온보딩 상태를 나란히 보여 준다. 읽기만 한다: 숫자 · 상태는 각 status.json 값이다.
하윤슬은 규칙에서 합성한 기준선이라 엔진 성능이 아니다. 그래서 시연 모드를 켰을 때만 메뉴에 보인다 (기본 꺼짐).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import json  # noqa: E402

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from ui.compare_data import (Run, ask_drafts, available_runs, checkbox_gap_rows, common_dates,  # noqa: E402
                             compare_rows, condition_label, condition_problems, filled_columns, find_item, first_case,
                             load_run, trail_rows)
from ui.freshness_data import day_label  # noqa: E402
from ui.viewer_data import (MISMATCH_COLORS, OUT_STATUSES, STATUS_COLORS, cell_css, checkbox_label,  # noqa: E402
                            fmt_date)


from ui.compare_data import api_runs
from ui.api_client import ApiClientError, choose_request, get_compare, source_label


@st.cache_data(show_spinner="파일 읽는 중…")
def _load(label: str, path: str, signature: tuple) -> Run:   # 파일 목록 · 크기 · 수정 시각이 바뀌면 다시 읽는다
    return load_run(label, Path(path))


def _signature(path: Path) -> tuple:
    return tuple((f.parent.name, f.stat().st_mtime_ns, f.stat().st_size) for f in sorted(path.glob("*/status.json")))


def _height(rows: int) -> int:
    return min(35 * (rows + 1) + 3, 800)        # 줄이 적으면 표 안 스크롤 없이 다 보이게


def _style(df: pd.DataFrame, columns: list[str]):
    return df.style.map(lambda v: cell_css(v, STATUS_COLORS), subset=columns)


# ── 사이드바 ─────────────────────────────────────────────────────────

with st.sidebar:
    st.header("정상 케이스와 비교")
    st.caption(source_label(st.session_state.get("data_source", "API")))
    st.caption("시연 모드 화면 — 끄면 메뉴에서 사라집니다")
    if st.session_state.get("data_source", "API") == "API":
        try:
            _, day = choose_request(st, compare=True)
            runs = api_runs(get_compare(day))
        except ApiClientError as error:
            st.error(str(error))
            st.stop()
    else:
        found = available_runs()
        if len(found) < 2:
            st.info("비교할 리플레이가 둘 다 있어야 합니다: out/replay/pipeline (채다온) · out/replay/normal (하윤슬, "
                    "scripts/build_normal_case.py → eval.replay --mock data/mock_normal --out out/replay/normal)")
            st.stop()
        try:
            runs = [_load(label, str(path), _signature(path)) for label, path in found]
        except (OSError, json.JSONDecodeError, ValidationError, ValueError) as e:
            st.error("리플레이 결과를 열 수 없습니다.")
            st.caption(f"{type(e).__name__}: {str(e).splitlines()[0][:200]}")
            st.stop()
        dates = common_dates(runs)
        if not dates:
            st.info("두 리플레이에 같은 날짜가 없습니다.")
            st.stop()
        day = st.select_slider("날짜", options=dates, value=dates[-1], format_func=day_label)
    only_different = st.toggle("상태가 다른 항목만", value=True)

# ── 본문 ─────────────────────────────────────────────────────────────

pairs = [(run, run.days[day], first_case(run.days[day])) for run in runs]
if any(case is None for _, _, case in pairs):
    st.info("이 날짜에 온보딩 중인 케이스가 없는 결과가 있습니다.")
    st.stop()

problems = condition_problems([(run.label, status_file) for run, status_file, _ in pairs])
if problems:                                # 날짜만 같고 조건이 다르면 나란히 놓지 않는다
    st.error("두 결과의 비교 조건이 달라 나란히 보지 않습니다.")
    for p in problems:
        st.markdown(f"- {p}")
    st.stop()

st.title(" vs ".join(case.name for _, _, case in pairs))
st.markdown(f"**{condition_label(pairs[0][1])}**")
st.caption("두 결과의 기준 시각 · 판정기 · 규칙 판이 같은 것을 확인했습니다. 정상 비교(합성)는 규칙에서 "
           "만든 기준선이라 엔진 성능 수치가 아닙니다 (E1-06). 이 화면은 읽기만 합니다.")

for col, (run, _, case) in zip(st.columns(len(pairs)), pairs):
    with col.container(border=True):
        st.markdown(f"**{case.name}** · {run.label}")
        st.caption(f"입사 {case.start_on:%Y-%m-%d} · 그날 양식 {case.template_version}")
        cells = st.columns(3)
        for i, s in enumerate(OUT_STATUSES):
            cells[i % 3].metric(s, case.summary.status[s])
        flagged = {m: n for m, n in case.summary.mismatch.items() if n}
        st.markdown(" ".join(f":{MISMATCH_COLORS[m]}-background[{m} {n}]" for m, n in flagged.items())
                    if flagged else ":green-background[불일치 없음]")

left, right = pairs[0][2], pairs[1][2]
cases = [left, right]
tab_items, tab_box, tab_trail, tab_ask = st.tabs(["항목별 비교", "체크박스 vs 파파라치", "증거 따라가기", "확인 요청 초안"])

with tab_items:
    rows = compare_rows(left, right, only_different=only_different)
    st.caption(f"{len(rows)} 항목" + (" (상태 · 불일치가 다른 것만)" if only_different else "")
               + " · 「-」 는 그날 그 사람 양식에 없는 항목")
    if rows:
        status_cols = [f"{left.name} 상태", f"{right.name} 상태"]
        df = pd.DataFrame(rows)[filled_columns(rows)]          # 비어 있는 불일치 열은 빼서 이름이 덜 잘리게
        st.dataframe(_style(df, status_cols), hide_index=True, width="stretch", height=_height(len(df)),
                     column_config={"이름": st.column_config.TextColumn(width="large")})
    else:
        st.info("두 사람의 항목 상태가 모두 같습니다.")

with tab_box:
    st.caption("체크박스는 ☑/☐ 만 압니다. 늦게 끝났는지 · 기한을 넘겼는지 · 막혔는지는 메일 · 캘린더 · 노션 흔적으로 "
               "엔진이 판정한 값입니다. 체크박스만 봐서는 안 보이는 항목만 모았습니다.")
    for case in cases:
        gap = checkbox_gap_rows(case)
        st.markdown(f"**{case.name}** · {len(gap)} 항목")
        if gap:
            st.dataframe(_style(pd.DataFrame(gap), ["파파라치"]), hide_index=True, width="stretch",
                         height=_height(len(gap)), column_config={"이름": st.column_config.TextColumn(width="large")})
        else:
            st.markdown(":green-background[체크박스와 흔적이 같은 이야기를 합니다]")

with tab_trail:
    ids = sorted({i.item_id for c in cases for i in c.items})
    different = [r["항목"] for r in compare_rows(left, right, only_different=True)]
    item_id = st.selectbox("항목", ids, index=ids.index(different[0]) if different else 0,
                           format_func=lambda x: f"{x} {(find_item(left, x) or find_item(right, x)).title}")
    st.caption("상태 뒤에 있는 흔적을 시각 순으로. 흔적마다 참조 ID 가 붙고, 흔적 없이 바뀐 상태는 없습니다.")
    for case in cases:
        item = find_item(case, item_id)
        if item is None:
            st.markdown(f"**{case.name}** — 그날 양식에 없는 항목")
            continue
        due = f" · 기한 {fmt_date(item.due)}" if item.due else ""
        st.markdown(f"**{case.name}** — {item.status} · 체크박스 {checkbox_label(item)}{due}")
        trail = trail_rows(item)
        if trail:
            st.dataframe(pd.DataFrame(trail), hide_index=True, width="stretch", height=_height(len(trail)))
        else:
            st.caption("아직 흔적 없음")

with tab_ask:
    st.caption("엔진이 남긴 확인 요청을 메일 모양으로 보여 줍니다. 에이전트는 보내지 않습니다 — 사람이 읽고 직접 보냅니다.")
    for case in cases:
        drafts = ask_drafts(case)
        st.markdown(f"**{case.name}** · 확인 요청 {len(drafts)}건")
        if not drafts:
            st.markdown(":green-background[물어볼 것 없음]")
        for d in drafts:
            with st.container(border=True):
                st.markdown(":gray-background[초안 · 보내지 않음] "
                            + " ".join(f":{MISMATCH_COLORS[m]}-background[{m}]" for m in d["mismatch"]))
                st.markdown(f"**받는 사람** {d['to']}")
                st.markdown(f"**제목** [확인 요청] {d['item_id']} {d['title']}")
                st.markdown(d["body"])
                template = f" · 템플릿 `{d['template']}`" if d["template"] else ""
                st.caption(f"{d['action']} · 근거 {' · '.join(d['refs'])}{template}")
