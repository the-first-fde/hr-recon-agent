"""③⑤ 증거 매칭과 상태 판정. 규칙: docs/02_status_model.md 2 · 3절. 백로그: E3-03 · E3-04 (이종은).

판정 순서 (처음 맞는 줄):
  1 조건 불해당 → 해당 없음
  2 done 증거 · 증거일 ≤ 기한 → 완료
  3 done 증거 · 증거일 > 기한 → 늦게 완료
  4 done 증거 없음 · 기한 지남 → 지연
  5 start 증거만 · 기한 전 → 진행 중
  6 나머지 → 예정
"""
from __future__ import annotations

from datetime import datetime

from recon.models import Case, CheckState, Event, Evidence, ItemState


def match_evidence(rule: dict, case: Case, events: list[Event]) -> list[Evidence]:
    """YAML 규칙 하나를 해석해 등급 A 증거를 만든다 (E3-03)."""
    raise NotImplementedError("E3-03")


def judge(rule: dict, case: Case, evidence: list[Evidence], check: CheckState | None,
          as_of: datetime, prev: ItemState | None = None) -> ItemState:
    """상태 · 완료일 · 불일치 · 이력 (E3-04)."""
    raise NotImplementedError("E3-04")
