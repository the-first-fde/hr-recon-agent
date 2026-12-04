"""Shared viewer regressions retained after E8-33 compare removal."""
import pytest
from ui.viewer_data import SAMPLE_PATH, STATUS_COLORS, cell_css


def test_cell_css_sets_text_color_only_for_known_values():
    assert cell_css("지연", STATUS_COLORS) == f"background-color: {STATUS_COLORS['지연']}; color: #1f2328"
    assert cell_css("-", STATUS_COLORS) == "" and cell_css(3, STATUS_COLORS) == ""


@pytest.mark.parametrize("page", ["app.py", "status_page.py", "freshness_page.py"])
def test_ui_pages_compile(page):
    """화면 파일은 테스트가 import 하지 않아 문법 오류를 못 잡는다 — 컴파일만 확인한다 (Streamlit 실행 없이)."""
    path = SAMPLE_PATH.parents[2] / "ui" / page
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
