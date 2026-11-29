"""④ 자유 문장 → 항목 연결 (LLM). 이 모듈 밖에서 LLM을 부르지 않는다 (ADR-004).

프롬프트: prompts/map_message.v1.md · 출력: MappingResult · 백로그: E4 (이종은).
"""
from __future__ import annotations

import re
from collections.abc import Collection
from datetime import timedelta, timezone

from recon.models import Case, Event, MappingResult

_KST = timezone(timedelta(hours=9))
_SPACE_KINDS = frozenset({"space_post", "space_reply"})
_PATTERNS = (
    re.compile(r"(?<!\d)\d{6}-?[1-4]\d{6}(?!\d)"),     # 주민등록번호
    re.compile(
        r"(?<!\d)(?:(?:01[016789]|02|0[3-6][1-5]|070)[- .]?\d{3,4}"
        r"|1[568]\d{2})[- .]?\d{4}(?!\d)"
    ),
    re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+@[\w-]+\.[\w.-]+"),  # 이메일
)


def redact(text: str) -> str:
    """LLM에 보내기 전 개인정보 패턴을 가린다 (docs/04_security.md S3)."""
    for p in _PATTERNS:
        text = p.sub("[가림]", text)
    return text


def should_map(event: Event, case: Case, general_affairs: Collection[str]) -> bool:
    """매핑 대상 사전 필터: 채널 · 상대 · 기간 · 입사자 이름 포함 (E4-02)."""
    if not case.name.strip():
        return False
    if isinstance(general_affairs, str):
        raise TypeError("general_affairs must be a collection of names, not str")
    if event.channel != "chat" or not event.text or not event.text.strip():
        return False

    timestamp = event.ts
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=_KST)
    if timestamp.astimezone(_KST).date() < case.confirmed_on:
        return False

    named = case.name in event.text
    if event.kind == "dm":
        counterparts = set(general_affairs) | {case.leader, case.buddy}
        counterparts.discard(None)
        return named and (event.actor in counterparts or event.target in counterparts)
    if event.kind in _SPACE_KINDS:
        return event.actor == case.name or named
    return False


def map_message(event: Event, case_names: list[str], candidates: list[str]) -> MappingResult | None:
    """스키마 검증 실패 시 1회 재시도 후 None. 후보 밖 item_id 도 None (E4-01)."""
    raise NotImplementedError("E4-01")
