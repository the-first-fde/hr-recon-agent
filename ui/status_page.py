"""온보딩 상태 대사 화면 (Streamlit 페이지). 백로그: E7-01 (박정현) · 결정: ADR-005.

    streamlit run ui/app.py      # 왼쪽 메뉴 「온보딩 상태」. 사이드바에서 파일 선택: bundle.json · 날짜별 status.json · 샘플

로컬에서만 연다. 읽기만 한다: 판정 · 집계 · 노션 쓰기 없음 (CLAUDE.md 9).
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

from ui.api_client import ApiClientError, choose_request, get_status, source_label  # noqa: E402
from ui.viewer_data import (ACTION_LABELS, MISMATCH_COLORS, OUT_MISMATCHES, OUT_STATUSES,  # noqa: E402
                            RUNNER_LABELS, STATUS_COLORS, Source, api_source, available_files, cell_css, checkbox_label,
                            digest_items, evidence_rows, filter_items, fmt_date, history_rows, item_rows, kst, load,
                            options, source_signature)


@st.cache_data(show_spinner="파일 읽는 중…")
def _load_status(path: str, signature: tuple) -> Source:  # 크기 · 수정 시각(ns)이 바뀌면 다시 읽는다
    return load(Path(path))


def _rel(p: Path) -> str:
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


def _badges(mismatch: list[str]) -> str:
    return " ".join(f":{MISMATCH_COLORS[m]}-background[{m}]" for m in mismatch)


def _style_status(df: pd.DataFrame):
    return df.style.map(lambda v: cell_css(v, STATUS_COLORS), subset=["상태"])


# ── 화면 ──────────────────────────────────────────────────────────

with st.sidebar:
    st.header("온보딩 상태 대사")
    st.caption(source_label(st.session_state.get("data_source", "API")))
    if st.session_state.get("data_source", "API") == "API":
        try:
            runner, requested_day = choose_request(st)
            src = api_source(get_status(runner, requested_day))
        except ApiClientError as error:
            st.error(str(error))
            st.stop()
    else:
        files = available_files()          # 코드가 정한 폴더에서 찾은 목록. 경로를 입력받지 않는다
        if not files:
            st.error("열 수 있는 파일이 없습니다 (out/replay · docs/samples).")
            st.stop()
        pick = st.selectbox("파일", range(len(files)), format_func=lambda k: _rel(files[k]))
        chosen = files[pick]
        try:
            src = _load_status(str(chosen), source_signature(chosen))
        except (OSError, json.JSONDecodeError, ValidationError, ValueError) as e:
            # 파일이 깨졌거나 출력 계약(docs/07)과 맞지 않을 때: 화면을 멈추고 이유만 보여 준다
            st.error(f"파일을 열 수 없습니다: {_rel(chosen)}")
            st.caption(f"{type(e).__name__}: {str(e).splitlines()[0][:200]}")
            st.stop()
    if src.runner != "pipeline":
        st.warning(f"{RUNNER_LABELS[src.runner]} — 엔진 결과가 아닙니다.")

    dates = src.dates
    if len(dates) > 1:
        day = st.select_slider("날짜 (매일 18:00 기준)", options=dates, value=dates[-1], format_func=fmt_date)
    else:
        day = dates[0]
        st.caption(f"날짜: {day:%Y-%m-%d}")
    status_file = src.days[day]

    cases = {c.case_id: c for c in status_file.cases}
    if not cases:
        st.info("이 날짜에 진행 중인 온보딩 케이스가 없습니다.")
        st.stop()
    case_id = st.selectbox("입사자", list(cases), format_func=lambda k: f"{cases[k].name} ({k})") \
        if len(cases) > 1 else next(iter(cases))
    case = cases[case_id]

    st.divider()
    st.subheader("걸러 보기")
    opts = options(case)
    only_mismatch = st.toggle("불일치만", value=False)
    statuses = st.multiselect("상태", opts["status"])
    owners = st.multiselect("담당", opts["owner"])
    phases = st.multiselect("단계", opts["phase"])
    st.divider()
    st.caption(f"규칙 · 양식: {status_file.rules_version}")

st.title(f"{case.name} 온보딩")
st.caption(f"{kst(status_file.as_of):%Y-%m-%d %H:%M} 기준 · 입사 {case.start_on:%Y-%m-%d} · 양식 {case.template_version}")

cols = st.columns(len(OUT_STATUSES))
for col, s in zip(cols, OUT_STATUSES):
    col.metric(s, case.summary.status[s])
cols = st.columns(len(OUT_MISMATCHES))
for col, m in zip(cols, OUT_MISMATCHES):
    col.metric(f"⚠ {m}", case.summary.mismatch[m])

items = filter_items(case.items, statuses=statuses, owners=owners, phases=phases, only_mismatch=only_mismatch)
tab_table, tab_digest, tab_detail = st.tabs(["현황 표", f"제안 ({len(digest_items(case.items))})", "항목 상세"])

with tab_table:
    st.caption(f"{len(items)} / {len(case.items)} 항목 · 상태 = 증거로 본 실제 상태, 체크박스 = 원래 체크리스트")
    if items:
        df = pd.DataFrame(item_rows(items))
        st.dataframe(
            _style_status(df), hide_index=True, width="stretch",
            column_config={
                "이름": st.column_config.TextColumn(width="large"),
                "틀린 날": st.column_config.TextColumn(help="체크박스가 실제 상태와 달랐던 날 수 (누적, 파일의 days_wrong)"),
                "근거": st.column_config.NumberColumn(help="근거 개수", format="%d건"),
            },
        )
    else:
        st.info("조건에 맞는 항목이 없습니다.")

with tab_digest:
    st.caption("인사 담당자에게 올라가는 제안. 이 화면에서는 승인하지 않습니다 (ADR-005).")
    shown = digest_items(items)
    if not shown:
        st.info("제안이 없습니다.")
    for i in shown:
        with st.container(border=True):
            st.markdown(f"**{i.item_id} · {i.title}**  {_badges(i.mismatch)}")
            for sug in i.suggestions:
                st.write(sug.text)
                meta = [ACTION_LABELS[sug.action]]
                if sug.target:
                    meta.append(f"대상: {sug.target}")
                if sug.template:
                    meta.append(f"템플릿: `{sug.template}`")
                st.caption(" · ".join(meta))
            if i.days_wrong:
                st.caption(f"체크박스 누적 불일치 {i.days_wrong}일")

with tab_detail:
    if not items:
        st.info("조건에 맞는 항목이 없습니다.")
    else:
        by_id = {i.item_id: i for i in items}
        default = next((k for k, i in by_id.items() if i.mismatch), next(iter(by_id)))
        pick = st.selectbox("항목", list(by_id), index=list(by_id).index(default),
                            format_func=lambda k: f"{k} · {by_id[k].title}")
        it = by_id[pick]
        st.subheader(f"{it.item_id} · {it.title}")
        if it.mismatch:
            st.markdown(_badges(it.mismatch))
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("상태", it.status)
        c2.metric("기한", fmt_date(it.due) or "-")
        c3.metric("완료일", fmt_date(it.completed_on) or "-")
        c4.metric("체크박스", checkbox_label(it))
        st.caption(f"{it.phase} · 담당 {it.owner}" + (f" (+{' · '.join(it.together)})" if it.together else "")
                   + f" · 증거 경로 {it.tier}" + ("" if it.applies else " · 이 입사자에게 해당 없음"))
        for sug in it.suggestions:
            st.info(sug.text)

        st.markdown("**근거**")
        if it.evidence:
            st.dataframe(pd.DataFrame(evidence_rows(it)), hide_index=True, width="stretch",
                         column_config={"확신도": st.column_config.NumberColumn(format="%.2f")})
        else:
            st.caption("근거 없음")

        st.markdown("**상태가 바뀐 날**")
        if it.history:
            st.dataframe(_style_status(pd.DataFrame(history_rows(it))), hide_index=True)
        else:
            st.caption("이력 없음")
