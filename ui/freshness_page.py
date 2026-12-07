"""자료 최신화 대사 화면 (Streamlit 페이지). 백로그: E8-07 (박정현) · 결정: ADR-005 · ADR-006 · 계약: docs/07 9절.

    streamlit run ui/app.py      # 왼쪽 메뉴 「자료 최신화」(기본)

바뀐 규칙(신호) → 고칠 곳 초안 → 사람이 원본을 고침 → 다음 실행에서 반영 확인. 이 흐름을 freshness.json 그대로 보여 준다.
읽기만 한다: 고칠지 · 반영됐는지 · 소급 대상인지는 파일 값이다. 원본(노션)에도 쓰지 않는다 (ADR-006).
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

from ui.calendar import choose_day  # noqa: E402
from ui.freshness_data import (FLOW_STEPS, OP_LABELS, REFLECTION_BADGES,  # noqa: E402
                               REFLECTION_COLORS, REFLECTION_ORDER, FreshnessSource, available_sources, case_progress,
                               api_source, change_text, check_text, day_headline, draft_copy_label, filter_proposals,
                               freshness_signature, knowledge_label, load_source, proposal_rows, retro_rows, retro_units,
                               selection_key, selection_label, signal_label, sort_proposals, source_index, source_list_key,
                               timeline, where)
from ui.viewer_data import RUNNER_LABELS, cell_css, dataframe_key, filter_select, kst  # noqa: E402
from ui.api_client import ApiClientError, choose_request, get_status, get_freshness, source_label  # noqa: E402


@st.cache_data(show_spinner="파일 읽는 중…")
def _load_freshness(path: str, signature: tuple) -> FreshnessSource:  # 파일 목록 · 크기 · 수정 시각이 바뀌면 다시 읽는다
    return load_source(Path(path))


def _rel(p: Path) -> str:
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


def _badge(status: str) -> str:
    return f":{REFLECTION_BADGES[status]}-background[{status}]"


def _style(df: pd.DataFrame, column: str):
    return df.style.map(lambda v: cell_css(v, REFLECTION_COLORS), subset=[column])


# ── 사이드바 ─────────────────────────────────────────────────────────

with st.sidebar:
    st.header("자료 최신화 대사")
    st.caption(source_label(st.session_state.get("data_source", "API")))
    if st.session_state.get("data_source", "API") == "API":
        try:
            runner, requested_day = choose_request(st, freshness=True)
            fresh = get_freshness(runner, requested_day)
            status = None
            try:
                status = get_status(runner, fresh.as_of.date())
            except ApiClientError:
                st.warning("같은 날 온보딩 상태를 읽을 수 없어 소급 대상의 진행 칸을 비웁니다.")
            src = api_source(fresh, status)
        except ApiClientError as error:
            st.error(str(error))
            st.stop()
        day = src.dates[0]
    else:
        source_files = available_sources()
        if not source_files:
            st.info("최신화 결과가 아직 없습니다 (out/replay/<runner> · out/notion/runs · docs/samples/freshness).")
            st.stop()
        pick = st.selectbox("결과", range(len(source_files)), format_func=lambda k: _rel(source_files[k]),
                            index=source_index(source_files, st.session_state.get("freshness_source")),
                            key=source_list_key(source_files))
        chosen = source_files[pick]
        st.session_state["freshness_source"] = str(chosen)
        try:
            src = _load_freshness(str(chosen), freshness_signature(chosen))
        except (OSError, json.JSONDecodeError, ValidationError, ValueError) as e:
            st.error(f"열 수 없습니다: {_rel(chosen)}")
            st.caption(f"{type(e).__name__}: {str(e).splitlines()[0][:200]}")
            st.stop()
        st.caption(f"출처: {src.source_label}")
        if src.kind == "live":
            day = st.selectbox("실행 시각 (KST)", src.dates, index=len(src.dates) - 1,
                               format_func=selection_label, key=selection_key(src))
        else:
            day = choose_day(st, src.dates, key="file_freshness_calendar", snapshots=src.dates)
    if src.kind != "live" and src.runner != "pipeline":
        st.warning(f"{RUNNER_LABELS[src.runner]} — 엔진 결과가 아닙니다.")


# ── 본문 ─────────────────────────────────────────────────────────────

st.title("자료 최신화")
versions = st.container()          # 날짜 선택 뒤 판 정보를 제목 아래에 채운다
if src.kind == "live":
    st.caption(f"출처: {src.source_label}")
    st.caption("제출 성과는 리플레이 실측 기준, 이 화면은 시연용 Notion 스냅샷 실행 (실제 재조회 증거는 #111)")
st.markdown("  →  ".join(f":blue-badge[{i}. {step}]" for i, step in enumerate(FLOW_STEPS, 1)))
st.caption("이 화면과 에이전트는 원본(노션)에 쓰지 않습니다. 초안과 근거만 내고, 고치는 것은 담당자입니다.")

doc = src.days[day]
with versions:
    st.divider()
    st.caption(f"지식: {doc.knowledge_version}")
    st.caption(f"규칙 · 양식: {doc.rules_version}")

st.subheader(day_headline(doc))

st.markdown("##### 변경 신호")
if not doc.signals:
    st.caption("이날까지 들어온 신호가 없습니다.")
for s in doc.signals:
    with st.container(border=True):
        st.markdown(f"**{signal_label(s)}**")
        if s.judgement == "확인 필요":
            st.markdown(f":red-background[확인 필요] {s.reason}")
        st.caption(f"근거 지식: {knowledge_label(s.knowledge)} · 참조 `{s.signal_id}`")

summary = doc.summary
retro_open = summary.retro["남음"] + summary.retro["확인 필요"]
c1, c2, c3, c4 = st.columns(4)
c1.metric("남음", summary.reflection["남음"])
c2.metric("확인 필요", summary.reflection["확인 필요"])
c3.metric("반영됨", summary.reflection["반영됨"])
c4.metric("소급 확인", retro_open, help="입사자 × 항목 건수. 남음 + 확인 필요")

c1, c2, c3, c4, c5, c6 = st.columns(6)
reflection = filter_select(c1, "반영 확인", [r for r in REFLECTION_ORDER if any(p.reflection.status == r for p in doc.proposals)])
judgement = filter_select(c2, "판정", sorted({p.judgement for p in doc.proposals}))
owners = filter_select(c3, "고칠 사람", sorted({p.target.owner for p in doc.proposals}))
sources = filter_select(c4, "바뀐 규칙", sorted({p.source.doc_id for p in doc.proposals}))
ops = filter_select(c5, "변경", [op for op in OP_LABELS if any(p.op == op for p in doc.proposals)],
                     format_func=OP_LABELS.get)
only_retro = c6.toggle("소급 대상 있음")
shown = sort_proposals(filter_proposals(doc.proposals, reflection=reflection, judgement=judgement,
                                        owners=owners, sources=sources, ops=ops, only_retro=only_retro))
try:
    progress = case_progress(src, day)
except (OSError, json.JSONDecodeError, ValidationError, ValueError) as e:   # 진행 칸만 비우고 목록 · 상세는 그대로
    progress = {}
    st.warning("같은 날 status.json 을 이 결과와 이을 수 없어 소급 대상의 「진행」 칸을 비웁니다.")
    st.caption(f"{type(e).__name__}: {str(e).splitlines()[0][:200]}")
retro = retro_rows(doc.proposals, progress)
tab_list, tab_retro = st.tabs(["목록", f"소급 대상 ({retro_units(retro)})"])
selected_proposal = None

with tab_list:
    st.caption(f"{len(shown)} / {len(doc.proposals)} 곳 · 확인 필요 → 남음 → 반영하지 않음 → 반영됨 순")
    if shown:
        event = st.dataframe(_style(pd.DataFrame(proposal_rows(shown)), "반영 확인"), hide_index=True, width="stretch",
                     on_select="rerun", selection_mode="single-row",
                     key=dataframe_key("proposal_rows", (doc.as_of, doc.runner, reflection, judgement, owners, sources, ops,
                                                  only_retro, [p.proposal_id for p in shown])),
                     column_config={"바꿀 내용": st.column_config.TextColumn(width="large"),
                                    "근거": st.column_config.NumberColumn(format="%d건")})
        if event.selection.rows:
            selected_proposal = shown[event.selection.rows[0]]
    else:
        st.info("조건에 맞는 곳이 없습니다.")

with tab_list:
    if selected_proposal is not None:
        p = selected_proposal
        pid = p.proposal_id
        st.subheader(f"{where(p)} · {OP_LABELS[p.op]}")
        st.markdown(f"반영 확인 {_badge(p.reflection.status)}  ·  판정 **{p.judgement}**"
                    + (f" — {p.reason}" if p.reason else ""))
        st.caption(f"고칠 사람: **{p.target.owner}** · 읽은 원본: {p.target.title}"
                   + (f" {p.target.version}" if p.target.version else "") + " · 에이전트는 원본에 쓰지 않습니다")

        left, right = st.columns(2)
        with left:
            st.markdown("**지금**")
            st.info(p.current or "(없음 — 새로 추가)")
        with right:
            st.markdown("**바꿀 내용**")
            st.success(p.proposed or "(삭제)")
        if copy_label := draft_copy_label(p):
            with st.expander(copy_label):
                st.code(p.proposed, language=None, wrap_lines=True)

        st.markdown("**근거**")
        st.caption(f"바뀐 지식: {knowledge_label(p.source)}")
        if p.quote:
            st.markdown(f"> {p.quote}")
        st.caption(" · ".join(f"`{ref}`" for ref in p.evidence_refs))

        st.markdown("**반영 확인**")
        st.caption(f"기준: {check_text(p.check)}")
        r = p.reflection
        if r.reason:
            st.warning(f"확인 필요: {r.reason}")
        if r.checked_on:
            seen = f" {r.observed_version}" if r.observed_version else ""
            st.caption(f"{r.checked_on:%Y-%m-%d} 원본{seen}에서 본 값: {r.observed or '-'}")
            if r.new_item_id:
                st.caption(f"원본에서 찾은 새 항목: **{r.new_item_id}**")
        else:
            st.caption("아직 원본과 대조하지 않았습니다.")
        if r.decision:
            d = r.decision
            st.caption(f"반영하지 않음 결정: {d.by} · {kst(d.at):%Y-%m-%d %H:%M}" + (f" · {d.note}" if d.note else "")
                       + f" · `{d.ref}`")

        if p.retro:
            st.markdown("**소급 대상**")
            st.dataframe(_style(pd.DataFrame(retro_rows([p], progress)), "체크리스트 반영"), hide_index=True,
                         width="stretch")

        steps = timeline(src, pid)
        if len(src.dates) > 1 and steps:
            st.markdown("**실행별 반영 확인** (값이 바뀐 실행만)" if src.kind == "live"
                        else "**날짜별 반영 확인** (값이 바뀐 날만)")
            st.dataframe(_style(pd.DataFrame(steps), "반영 확인"), hide_index=True, width="stretch")

with tab_retro:
    st.caption("바뀐 내용이 생기기 전에 온보딩을 시작해 진행 중에 새로 챙겨야 하는 사람. 한 줄은 입사자 한 명의 항목 하나. "
               "「체크리스트 반영」은 그 사람"
               " 체크리스트에 항목이 생겼는지, 「진행」은 같은 날 온보딩 상태 판정(status.json)입니다")
    if retro:
        st.dataframe(_style(pd.DataFrame(retro), "체크리스트 반영"), hide_index=True, width="stretch")
    else:
        st.info("소급 대상이 없습니다.")
