"""온보딩 대사 리플레이 뷰어 (Streamlit). 백로그: E7-01 (박정현) · 결정: ADR-005.

    pip install -e ".[ui]"
    streamlit run ui/app.py                         # out/replay/bundle.json, 없으면 샘플
    streamlit run ui/app.py -- --file 경로.json     # bundle.json 이든 status.json 이든

로컬에서만 연다. 읽기만 한다: 판정 · 집계 · 노션 쓰기 없음 (CLAUDE.md 9).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from ui.viewer_data import (ACTION_LABELS, BUNDLE_PATH, MISMATCH_COLORS, OUT_MISMATCHES,  # noqa: E402
                            OUT_STATUSES, SAMPLE_PATH, STATUS_COLORS, Source, checkbox_label, digest_items,
                            evidence_rows, filter_items, fmt_date, history_rows, item_rows, load, options,
                            safe_input_path)


def _arg_file() -> Path | None:
    """--file 은 out/ · docs/samples/ 안의 .json 만 받는다 (viewer_data.safe_input_path)."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    args, _ = ap.parse_known_args(sys.argv[1:])
    return safe_input_path(args.file) if args.file else None


@st.cache_data(show_spinner="파일 읽는 중…")
def _load(path: str | None, mtime: float) -> Source:  # mtime 은 파일이 바뀌면 다시 읽게 하는 키
    return load(Path(path) if path else None)


def _source() -> Source:
    try:
        path = _arg_file()
    except ValueError as e:
        st.error(str(e))
        st.stop()
    target = path or (BUNDLE_PATH if BUNDLE_PATH.exists() else SAMPLE_PATH)
    return _load(str(path) if path else None, target.stat().st_mtime)


def _badges(mismatch: list[str]) -> str:
    return " ".join(f":{MISMATCH_COLORS[m]}-background[{m}]" for m in mismatch)


def _style_status(df: pd.DataFrame):
    return df.style.map(lambda v: f"background-color: {STATUS_COLORS.get(v, '')}", subset=["상태"])


# ── 화면 ──────────────────────────────────────────────────────────

st.set_page_config(page_title="온보딩 대사 뷰어", page_icon="🧾", layout="wide")

src = _source()

with st.sidebar:
    st.header("온보딩 대사 뷰어")
    if src.is_sample:
        st.warning("샘플 데이터입니다 (docs/samples). 엔진 결과가 아닙니다.")
    st.caption(f"파일: `{src.path.relative_to(ROOT) if src.path.is_relative_to(ROOT) else src.path}`")

    dates = src.dates
    if len(dates) > 1:
        day = st.select_slider("날짜 (매일 18:00 기준)", options=dates, value=dates[-1], format_func=fmt_date)
    else:
        day = dates[0]
        st.caption(f"날짜: {day:%Y-%m-%d} (하루치 파일)")
    status_file = src.days[day]

    cases = {c.case_id: c for c in status_file.cases}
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
st.caption(f"{status_file.as_of:%Y-%m-%d %H:%M} 기준 · 입사 {case.start_on:%Y-%m-%d} · 양식 {case.template_version}")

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
            st.write(i.suggestion.text)
            meta = [ACTION_LABELS[i.suggestion.action]]
            if i.suggestion.target:
                meta.append(f"대상: {i.suggestion.target}")
            if i.suggestion.template:
                meta.append(f"템플릿: `{i.suggestion.template}`")
            if i.days_wrong:
                meta.append(f"체크박스 {i.days_wrong}일째 틀림")
            st.caption(" · ".join(meta))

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
        if it.suggestion:
            st.info(it.suggestion.text)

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
