"""④ 자유 문장 → 항목 연결 (LLM). 이 모듈 밖에서 LLM을 부르지 않는다 (ADR-004).

프롬프트: prompts/map_message.v1.md · 출력: MappingResult · 백로그: E4 (이종은).
"""
from __future__ import annotations

import re

from recon.models import Event, MappingResult

_PATTERNS = [
    re.compile(r"01[016789]-?\d{3,4}-?\d{4}"),          # 휴대전화
    re.compile(r"\d{6}-?[1-4]\d{6}"),                   # 주민등록번호
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),            # 이메일
]


def redact(text: str) -> str:
    """LLM에 보내기 전 개인정보 패턴을 가린다 (docs/04_security.md S3)."""
    for p in _PATTERNS:
        text = p.sub("[가림]", text)
    return text


def should_map(event: Event) -> bool:
    """매핑 대상 사전 필터: 채널 · 상대 · 기간 · 입사자 이름 포함 (E4-02)."""
    raise NotImplementedError("E4-02")


def map_message(event: Event, case_names: list[str], candidates: list[str]) -> MappingResult | None:
    """스키마 검증 실패 시 1회 재시도 후 None. 후보 밖 item_id 도 None (E4-01)."""
    raise NotImplementedError("E4-01")
