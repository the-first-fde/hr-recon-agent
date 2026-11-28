"""①③ 수집기. 설계: docs/01_architecture.md 3절.

판정 엔진은 MockCollector 인지 McpCollector 인지 모른다.
허용 목록 밖 속성을 읽지 않는다 (docs/04_security.md 2절).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Protocol

from recon.models import Case, CheckState, Event


class Collector(Protocol):
    def cases(self, as_of: datetime) -> list[Case]: ...
    def events(self, case: Case, since: datetime, until: datetime) -> list[Event]: ...
    def checklist_state(self, case: Case, as_of: datetime) -> dict[str, CheckState]: ...


class MockCollector:
    """data/mock/*.jsonl 을 읽는다. 리플레이 · 데모용 (E1 · E5)."""

    def __init__(self, mock_dir: Path = Path("data/mock")) -> None:
        self.mock_dir = mock_dir

    def cases(self, as_of: datetime) -> list[Case]:
        raise NotImplementedError("E1-02")

    def events(self, case: Case, since: datetime, until: datetime) -> list[Event]:
        raise NotImplementedError("E1-02")

    def checklist_state(self, case: Case, as_of: datetime) -> dict[str, CheckState]:
        raise NotImplementedError("E1-04")


class McpCollector:
    """구글 워크스페이스 · 노션 MCP. 다음 단계 (이번 범위 밖)."""
