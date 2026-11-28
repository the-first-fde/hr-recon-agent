"""⑥ 출력: 현황 표 · 다이제스트 · 타임라인. 백로그: E3-05 (이종은).

다이제스트 순서: 체크 제안 → 막힘 신호 → 지연 → 근거 확인 → 확인 문구 초안(prompts/ask_templates.md).
근거 인용은 한 문장 이하, redact() 를 거친다.
"""
from __future__ import annotations

from recon.models import Case, ItemState


def status_table(case: Case, states: list[ItemState]) -> str:
    raise NotImplementedError("E3-05")


def digest(case: Case, states: list[ItemState]) -> str:
    raise NotImplementedError("E3-05")


def timeline(case: Case, states: list[ItemState]) -> str:
    raise NotImplementedError("E3-05")
