"""파파라치 에이전트 로컬 뷰어 (Streamlit). 백로그: E7-01 · E7-06 · E8-07 (박정현) · 결정: ADR-005.

    pip install -e ".[ui]"
    streamlit run ui/app.py      # 왼쪽 메뉴: 자료 최신화 (기본) · 온보딩 상태

로컬에서만 연다. 읽기만 한다: 판정 · 집계 · 노션 쓰기 없음 (CLAUDE.md 9).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="파파라치 에이전트 뷰어", page_icon="🧾", layout="wide")
pages = [
    st.Page("freshness_page.py", title="자료 최신화", icon="🔄", default=True),   # 2차 인터뷰 뒤 중심 (E8)
    st.Page("status_page.py", title="온보딩 상태", icon="🧾"),
]
with st.sidebar:
    from ui.api_client import select_source
    select_source(st)
st.navigation(pages).run()
