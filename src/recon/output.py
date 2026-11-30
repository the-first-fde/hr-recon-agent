"""출력 계약 모델: status.json · manifest.json · bundle.json · score.json.

문서: docs/07_output_contract.md (이 파일과 문서가 다르면 문서를 먼저 고치고 같은 PR에서 맞춘다)

- 백엔드(E3 · E5)는 이 모델로 만들고 write_json 으로만 쓴다. 손으로 dict 를 만들지 않는다 (07 5절 4)
- 프론트(E7)는 schemas/*.schema.json 을 보고 읽는다. 판정은 하지 않는다 (07 1절)
- 키 이름을 바꾸거나 지우면 SCHEMA_VERSION 을 올리고 scripts/export_schemas.py 를 다시 돌린다
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from recon.models import Mismatch, Status

SCHEMA_VERSION = "1.0"

# 07 4절 값 목록. 「다시 확인 후 완료」는 status 값이 아니다
OutStatus = Literal["완료", "늦게 완료", "진행 중", "지연", "예정", "해당 없음"]
OutMismatch = Literal["체크 제안", "근거 확인", "날짜 차이", "막힘 신호"]
Phase = Literal[
    "합격 확정 직후", "입사 전 D-14", "입사 전 D-7", "입사 전 D-3 ~ D-1", "첫날 오전 · 공통",
    "첫날 오후 · 팀별", "첫 주", "30일", "60일", "90일 · 수습 종료",
]
Tier = Literal["auto", "partial", "manual"]
Party = Literal["인사", "총무", "리더", "버디", "입사자", "대표"]
OUT_STATUSES: tuple[str, ...] = OutStatus.__args__  # type: ignore[attr-defined]
OUT_MISMATCHES: tuple[str, ...] = OutMismatch.__args__  # type: ignore[attr-defined]
DONE_STATUSES = {"완료", "늦게 완료"}


class _Strict(BaseModel):
    # 07 5절 2: 키를 빼지 않는다 → 기본값을 두지 않고 모든 키를 필수로 둔다. 모르는 키도 막는다
    model_config = ConfigDict(extra="forbid")


class Checkbox(_Strict):
    checked: bool
    checked_on: date | None


class EvidenceOut(_Strict):
    grade: Literal["A", "B", "H"]      # H: 사람이 체크박스로 확인 (manual 항목)
    role: Literal["start", "done", "blocker"]
    channel: Literal["gmail", "chat", "calendar", "notion", "form", "drive", "checklist"]
    kind: str
    ref: str
    ts: datetime
    title: str | None
    quote: str | None = Field(max_length=60)   # redact() 를 거친 값만
    actor: str | None
    confidence: float | None = Field(ge=0.0, le=1.0)
    source: str | None

    @model_validator(mode="after")
    def _grade_rules(self) -> "EvidenceOut":
        if (self.grade == "B") != (self.confidence is not None):
            raise ValueError("confidence 는 등급 B 에만 넣는다")
        if (self.grade == "H") != (self.channel == "checklist"):
            raise ValueError("등급 H 는 channel=checklist 와 짝이다")
        return self


class HistoryOut(_Strict):
    """상태 · 불일치 · 체크박스 중 하나라도 바뀐 날만 한 줄 (07 3절). 「다시 확인 후 완료」를 화면에 보여 주는 근거."""

    date: date
    status: OutStatus
    mismatch: list[OutMismatch]
    checked: bool


class Suggestion(_Strict):
    action: Literal["check", "ask", "fix_date", "review"]
    target: str | None
    text: str
    template: str | None


class ItemStatus(_Strict):
    item_id: str = Field(pattern=r"^ON-\d{2}$")
    title: str
    phase: Phase
    owner: Party
    together: list[Party]
    tier: Tier
    applies: bool
    due: date | None
    status: OutStatus
    completed_on: date | None
    checkbox: Checkbox
    mismatch: list[OutMismatch]
    days_wrong: int = Field(ge=0)
    evidence: list[EvidenceOut]
    history: list[HistoryOut]
    suggestions: list[Suggestion]   # 인사 담당자에게 올릴 제안. 없으면 [] (07 8절 합의: 배열)

    @model_validator(mode="after")
    def _consistent(self) -> "ItemStatus":
        sid = self.item_id
        if not self.applies and (self.status != "해당 없음" or self.due is not None):
            raise ValueError(f"{sid}: applies=false 면 status=해당 없음 · due=null")
        if self.applies and self.status == "해당 없음":
            raise ValueError(f"{sid}: 해당 없음인데 applies=true")
        if (self.status in DONE_STATUSES) != (self.completed_on is not None):
            raise ValueError(f"{sid}: completed_on 은 완료 · 늦게 완료일 때만, 그때는 반드시")
        if self.status in DONE_STATUSES:
            done = [e for e in self.evidence if e.role == "done"]
            if not done:
                raise ValueError(f"{sid}: 완료 상태인데 done 증거가 없음 (CLAUDE.md 5)")
            if self.completed_on not in {e.ts.date() for e in done}:
                # all_of 매치는 마지막 조건이 만족된 시각이 증거 시각이라, 「가장 이른 done 증거」가 아닐 수 있다 (07 3절)
                raise ValueError(f"{sid}: completed_on 은 done 증거 가운데 하나의 날짜여야 한다 (02 2절)")
            if self.due and (self.completed_on > self.due) != (self.status == "늦게 완료"):
                raise ValueError(f"{sid}: 완료일 > 기한 이면 늦게 완료, 아니면 완료 (02 2절)")
        if [e.ts for e in self.evidence] != sorted(e.ts for e in self.evidence):
            raise ValueError(f"{sid}: evidence 는 시각 순")
        days = [h.date for h in self.history]
        if days != sorted(days) or len(days) != len(set(days)):
            raise ValueError(f"{sid}: history 는 날짜 순 · 하루 한 줄")
        if self.history:
            last = self.history[-1]
            if (last.status, last.mismatch, last.checked) != (self.status, self.mismatch, self.checkbox.checked):
                raise ValueError(f"{sid}: history 마지막 줄이 지금 status · mismatch · checkbox 와 다름")
        if len(set(self.mismatch)) != len(self.mismatch):
            raise ValueError(f"{sid}: mismatch 가 겹침")
        return self


class Summary(_Strict):
    status: dict[OutStatus, int]
    mismatch: dict[OutMismatch, int]

    @model_validator(mode="after")
    def _all_keys(self) -> "Summary":
        # 07 3절: 6개 · 4개 키를 항상 다 넣는다 (0도)
        if set(self.status) != set(OUT_STATUSES) or set(self.mismatch) != set(OUT_MISMATCHES):
            raise ValueError("summary 에는 상태 6개 · 불일치 4개 키가 모두 있어야 한다")
        return self


class CaseStatus(_Strict):
    case_id: str
    name: str
    start_on: date
    template_version: str
    summary: Summary
    items: list[ItemStatus]

    @model_validator(mode="after")
    def _summary_matches_items(self) -> "CaseStatus":
        ids = [i.item_id for i in self.items]
        if ids != sorted(ids) or len(ids) != len(set(ids)):
            raise ValueError("items 는 item_id 순서, 겹치지 않게")
        for s in OUT_STATUSES:
            if self.summary.status[s] != sum(i.status == s for i in self.items):
                raise ValueError(f"summary.status[{s}] 가 items 와 다름")
        for m in OUT_MISMATCHES:
            if self.summary.mismatch[m] != sum(m in i.mismatch for i in self.items):
                raise ValueError(f"summary.mismatch[{m}] 가 items 와 다름")
        return self

    @staticmethod
    def summarize(items: list[ItemStatus]) -> Summary:
        """백엔드가 summary 를 손으로 세지 않게."""
        return Summary(status={s: sum(i.status == s for i in items) for s in OUT_STATUSES},
                       mismatch={m: sum(m in i.mismatch for i in items) for m in OUT_MISMATCHES})


Runner = Literal["pipeline", "baseline", "sample"]


class StatusFile(_Strict):
    schema_version: Literal["1.0"]
    as_of: datetime
    runner: Runner           # 누가 만들었나: 엔진(pipeline) · 체크박스 기준선(baseline) · 손으로 만든 샘플
    rules_version: str
    cases: list[CaseStatus]


class ManifestCase(_Strict):
    case_id: str
    name: str


class Manifest(_Strict):
    schema_version: Literal["1.0"]
    generated_at: datetime
    from_: date = Field(alias="from")
    to: date
    at: str = Field(pattern=r"^\d{2}:\d{2}$")
    cases: list[ManifestCase]
    dates: list[date]
    runner: Runner
    mapper: str | None        # 등급 B 매핑에 쓴 매퍼 (예: "claude-sonnet-5-5 · prompts/mapping_v1"). 없으면 null
    rules_version: str

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Bundle(_Strict):
    manifest: Manifest
    days: dict[date, StatusFile]

    @model_validator(mode="after")
    def _days_match_manifest(self) -> "Bundle":
        if sorted(self.days) != sorted(self.manifest.dates):
            raise ValueError("bundle.days 의 날짜가 manifest.dates 와 다름")
        return self


class Count(_Strict):
    match: int = Field(ge=0)
    total: int = Field(ge=0)


class M1(_Strict):
    auto: Count
    all: Count


class WrongItem(_Strict):
    item_id: str
    truth: str
    judged: str
    reason: str


class ScoreFile(_Strict):
    as_of: datetime
    m1: M1
    m2: Count
    m3: dict[str, int | None]
    m4: dict[Literal["item_days"], int]
    m5: dict[Literal["false_positive"], int]
    wrong: list[WrongItem]


# ── 읽기 · 쓰기 (양쪽이 같은 함수를 쓴다) ─────────────────────────────

OUT_DIR = Path("out")


def replay_dir(runner: str, out_dir: Path = OUT_DIR) -> Path:
    """판정기별 리플레이 폴더: out/replay/<runner>/ (07 2절). 엔진 · 기준선 결과가 서로 덮어쓰지 않게."""
    return out_dir / "replay" / runner


def status_path(day: date, run_dir: Path) -> Path:
    """run_dir(= replay_dir(...)) 아래 그날 파일: <run_dir>/<YYYY-MM-DD>/status.json"""
    return run_dir / day.isoformat() / "status.json"


def write_json(model: BaseModel, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(model.model_dump(mode="json", by_alias=True), ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def read_status(path: Path) -> StatusFile:
    return StatusFile.model_validate_json(path.read_text(encoding="utf-8"))


# models.py 의 Status · Mismatch 문자열과 계약 값이 같은지 (tests/test_output_contract.py 가 확인)
_MODEL_STATUSES = {s.value for s in Status} - {"다시 확인 후 완료"}
_MODEL_MISMATCHES = {m.value for m in Mismatch}
