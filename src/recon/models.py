"""핵심 데이터 모델. 설계: docs/01_architecture.md 6절, docs/02_status_model.md.

데이터팩 용어(상태 이름 등)는 여기서 한 번만 정의한다.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import ClassVar, Literal

from pydantic import BaseModel, Field, model_validator


class Status(str, Enum):
    """양식 v3.2 상태. 「다시 확인 후 완료」는 판정 상태가 아니라 이력이다."""

    DONE = "완료"
    DONE_LATE = "늦게 완료"
    RECHECKED = "다시 확인 후 완료"  # 정답 CSV 해석용. 판정 결과로는 쓰지 않는다
    IN_PROGRESS = "진행 중"
    DELAYED = "지연"
    PLANNED = "예정"
    NOT_APPLICABLE = "해당 없음"


class Mismatch(str, Enum):
    CHECK_SUGGESTED = "체크 제안"
    EVIDENCE_MISSING = "근거 확인"
    DATE_DIFF = "날짜 차이"
    BLOCKER = "막힘 신호"


Channel = Literal["gmail", "chat", "calendar", "notion", "form", "drive"]
Grade = Literal["A", "B"]
Role = Literal["start", "done", "blocker"]

# 채널별 이벤트 kind = scripts/build_mock_events.py (E1) 가 실제로 내는 값 + docs/05 1절 표.
# 수집기(Mock · Mcp)와 증거 규칙(rules/evidence_rules.yaml)은 이 목록 밖의 kind 를 쓰지 않는다.
# 새 kind 가 필요하면 여기와 docs/05_evaluation.md 1절 표를 같은 PR에서 고친다.
KINDS: dict[str, frozenset[str]] = {
    "gmail": frozenset({"sent", "received", "reply", "esign_notice"}),
    "chat": frozenset({"dm", "space_post", "space_reply", "space_member_added"}),
    "calendar": frozenset({"event_created", "event_ended", "declined"}),
    "notion": frozenset({"db_field_set", "db_row_created", "page_created", "page_checkbox",
                         "page_block_filled", "page_edited", "form_submission"}),
    "form": frozenset({"response", "status_note"}),  # status_note: 05의 「마감 · n명 회신」 같은 상황 기록
    "drive": frozenset({"file_created", "sheet_row_added"}),
}


class Case(BaseModel):
    case_id: str
    name: str
    department: str | None = None
    confirmed_on: date
    start_on: date
    career: bool
    laptop: bool
    first_office_day: date
    leader: str
    buddy: str | None = None
    template_version: str = "v3.2"
    template_history: list[dict] = Field(default_factory=list)  # [{"from": "2026-09-03", "version": "v3.1"}]
    aliases: list[str] = Field(default_factory=list)  # 이름 매칭용 (예: "채다온님")


class Event(BaseModel):
    ts: datetime
    channel: Channel
    kind: str
    actor: str | None = None
    target: str | None = None
    title: str | None = None
    text: str | None = None
    ref: str
    case_hint: str | None = None
    source: str | None = None  # 데이터팩 위치 (예: "05#6")

    @model_validator(mode="after")
    def _kind_matches_channel(self) -> "Event":
        if self.kind not in KINDS[self.channel]:
            raise ValueError(f"{self.channel} 채널에 없는 kind: {self.kind!r} (models.KINDS)")
        return self


class Evidence(BaseModel):
    item_id: str
    grade: Grade
    role: Role
    ref: str
    ts: datetime
    note: str | None = None


class CheckState(BaseModel):
    item_id: str
    checked: bool
    checked_on: date | None = None


class ItemState(BaseModel):
    item_id: str
    due: date | None
    status: Status
    checked: bool = False
    completed_on: date | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    mismatch: list[Mismatch] = Field(default_factory=list)
    history: list[tuple[date, Status]] = Field(default_factory=list)


class MappingResult(BaseModel):
    """LLM 출력 스키마 (conventions/agent_authoring.md 4절)."""

    case: str | None
    item_id: str | None
    signal: Literal["done", "blocker", "question", "unrelated"]
    confidence: float = Field(ge=0.0, le=1.0)
    quote: str = Field(max_length=60)
    reason: str

    MIN_CONFIDENCE: ClassVar[float] = 0.7  # 이보다 낮으면 증거로 쓰지 않는다
