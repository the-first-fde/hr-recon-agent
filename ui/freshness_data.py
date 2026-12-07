"""최신화 화면이 읽는 freshness.json 을 불러오고 화면 모양으로 펼친다. 백로그: E8-07 (박정현).

원칙 (ADR-005 · docs/07 1절 · 9절): 판정 · 집계 · 문구 생성을 하지 않는다.
고칠지 말지 · 반영 확인 · 소급 대상 · summary 는 파일 값을 그대로 쓴다. 여기서는 읽기 · 검증 · 걸러 보기 · 정렬 ·
표시용 문자열만 만든다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from recon.clock import kst_date
from recon.output import (ChangeProposal, ChangeSignal, FreshnessFile, KnowledgeRef, ReflectionCheck,
                          StatusFile, freshness_path, status_path)
from ui.viewer_data import ALLOWED_DIRS, REPLAY_ROOT, ROOT, RUNNER_ORDER, fmt_date, kst, safe_input_path, source_signature

SAMPLE_DIR = ROOT / "docs" / "samples" / "freshness"     # 리플레이 폴더와 같은 모양 (07 9절 샘플)
# 실조회 결과(E8-21 recon.notion_live)와 같은 규약. 화면은 엔진 모듈을 가져오지 않고, 같음은 테스트가 지킨다
LIVE_ROOT = ROOT / "out" / "notion" / "runs"
LIVE_PREFIX = "notion · "                       # docs/07 knowledge_version
# 시연은 데이터팩으로 만든 모의 Notion 스냅샷도 이 경로로 들어온다. 실제 재조회 증거는 #111 에 따로 남긴다 (#128 리뷰)
LIVE_LABEL = "Notion 스냅샷 실행"
RUN_NAME = re.compile(r"[0-9]{8}T[0-9]{6}")    # 실행 폴더 = as_of(KST) %Y%m%dT%H%M%S

# 표시 전용 이름 · 색 · 순서
OP_LABELS: dict[str, str] = {"add": "추가", "modify": "수정", "remove": "삭제"}
CHANNEL_LABELS: dict[str, str] = {"gmail": "메일", "chat": "챗 스페이스", "notion": "노션", "drive": "드라이브"}
REFLECTION_COLORS: dict[str, str] = {
    "반영됨": "#d3f0dc", "남음": "#fbe9c6", "반영하지 않음": "#ececec", "확인 필요": "#f8d0d0",
}
REFLECTION_BADGES: dict[str, str] = {"반영됨": "green", "남음": "orange", "반영하지 않음": "gray", "확인 필요": "red"}
# 사람이 먼저 봐야 할 것부터: 확인 필요 → 남음 → 반영하지 않음 → 반영됨 (정렬만, 값은 그대로)
REFLECTION_ORDER: tuple[str, ...] = ("확인 필요", "남음", "반영하지 않음", "반영됨")
WEEKDAYS = "월화수목금토일"
FLOW_STEPS: tuple[str, ...] = ("바뀐 규칙", "고칠 곳 초안", "담당자가 원본 수정", "다음 실행에서 반영 확인")


@dataclass(frozen=True)
class FreshnessSource:
    """API, 날짜별 리플레이 · 샘플 또는 실행 시각별 실조회."""
    path: Path | None
    days: dict[date | datetime, FreshnessFile]
    kind: Literal["live", "replay", "sample", "api"]
    status_days: dict[date, StatusFile] | None = None

    @property
    def dates(self) -> list[date | datetime]:
        return sorted(self.days)

    @property
    def runner(self) -> str:
        return self.days[self.dates[-1]].runner

    @property
    def source_label(self) -> str:
        if self.kind == "live":
            return LIVE_LABEL
        if self.kind == "sample":
            return "샘플"
        return {"pipeline": "리플레이 엔진", "baseline": "기준선", "sample": "샘플"}[self.runner]


def _is_live(path: Path) -> bool:
    return path.resolve() == LIVE_ROOT.resolve()


def _live_runs(path: Path) -> list[Path]:
    if not path.is_dir():
        return []
    return sorted(p for p in path.iterdir() if p.is_dir() and RUN_NAME.fullmatch(p.name))


def api_source(doc: FreshnessFile, status: StatusFile | None = None) -> FreshnessSource:
    return FreshnessSource(None, {kst_date(doc.as_of): doc}, "api",
                           {kst_date(status.as_of): status} if status is not None else {})


def available_sources() -> list[Path]:
    """엔진 → 기준선 → 실조회 → 샘플. 깨진 실조회 실행도 로더에서 이유를 표시한다."""
    dirs = [REPLAY_ROOT / r for r in RUNNER_ORDER] + [LIVE_ROOT, SAMPLE_DIR]
    return [d for d in dirs if (_live_runs(d) if _is_live(d)
                               else d.is_dir() and any(d.glob("*/freshness.json")))]


def freshness_signature(path: Path) -> tuple:
    """실조회는 실행 폴더 추가 · 삭제와 중첩 파일 변경도 캐시에 반영한다."""
    if not _is_live(path):
        return source_signature(path)
    entries = []
    for run in _live_runs(path):
        entries.append((run.name, 0, 0))  # 빈 실행도 로더에서 오류로 표시해야 한다
        for f in sorted(run.glob("*/freshness.json")):
            stat = f.stat()
            entries.append((f.relative_to(path).as_posix(), stat.st_mtime_ns, stat.st_size))
    return tuple(entries)


def _read(path: Path, allowed: tuple[Path, ...]) -> FreshnessFile:
    return FreshnessFile.model_validate_json(safe_input_path(path, allowed).read_text(encoding="utf-8"))


def _load_live(path: Path, allowed: tuple[Path, ...]) -> FreshnessSource:
    days: dict[datetime, FreshnessFile] = {}
    for run in _live_runs(path):
        files = sorted(run.glob("*/freshness.json"))
        if len(files) != 1:
            raise ValueError(f"실행마다 freshness.json 이 정확히 하나여야 합니다: {run}")
        doc = _read(files[0], allowed)
        at = kst(doc.as_of)
        if at in days:
            raise ValueError(f"같은 as_of 실행이 둘입니다: {run}")
        if run.name != at.strftime("%Y%m%dT%H%M%S") or freshness_path(at.date(), run) != files[0]:
            raise ValueError(f"실행 폴더 · 날짜와 as_of 가 다릅니다: {files[0]}")
        if not doc.knowledge_version.startswith(LIVE_PREFIX):
            raise ValueError(f"실조회 지식 판은 {LIVE_PREFIX!r} 로 시작해야 합니다: {files[0]}")
        days[at] = doc
    if not days:
        raise ValueError(f"실조회 실행이 없습니다: {path}")
    return FreshnessSource(path, days, "live")


def load_source(path: str | Path, allowed: tuple[Path, ...] = ALLOWED_DIRS) -> FreshnessSource:
    """폴더면 그 아래 날짜별 freshness.json 전부, 파일이면 그 하나. 모두 계약 모델로 검증한다."""
    path = Path(path)
    if _is_live(path):
        return _load_live(path, allowed)
    if path.is_dir():
        files = sorted(path.glob("*/freshness.json"))
        if not files:
            raise ValueError(f"freshness.json 이 없습니다: {path}")
    else:
        files = [path]
    days: dict[date, FreshnessFile] = {}
    for f in files:
        doc = _read(f, allowed)
        day = kst_date(doc.as_of)          # 폴더 이름은 KST 날짜 (recon.clock)
        if path.is_dir() and freshness_path(day, path) != f:
            raise ValueError(f"폴더 날짜와 as_of 가 다릅니다: {f}")
        days[day] = doc
    runners = sorted({doc.runner for doc in days.values()})
    if len(runners) > 1:
        # 마지막 날 runner 만 보고 경고하면 앞 날짜의 샘플 · 기준선이 엔진 결과로 보인다 (#87 리뷰). 섞이면 열지 않는다
        raise ValueError(f"한 폴더에 판정기가 섞여 있습니다: {' · '.join(runners)}")
    sample = path.resolve() == SAMPLE_DIR.resolve() or runners == ["sample"]
    return FreshnessSource(path, days, "sample" if sample else "replay")


# ── 표시용 문자열 ──────────────────────────────────────────────────────

def where(p: ChangeProposal) -> str:
    """고칠 곳. 새 항목은 들어갈 묶음과, 반영된 뒤 원본에서 찾은 번호를 같이 쓴다."""
    t = p.target
    if t.item_id:
        return f"{t.title} · {t.item_id}"
    found = f" → {p.reflection.new_item_id}" if p.reflection.new_item_id else ""
    return f"{t.title} · 「{t.section}」{found}"


def day_label(d: date) -> str:
    """날짜 버튼 · 제목용: 11-18 (수)."""
    return f"{d:%m-%d} ({WEEKDAYS[d.weekday()]})"


def source_index(sources: list[Path], previous: str | None) -> int:
    """결과 목록에 폴더가 생기거나 없어져도 고른 폴더를 유지한다. 없어졌으면 첫 항목 (#128 리뷰)."""
    keys = [str(p) for p in sources]
    return keys.index(previous) if previous in keys else 0


def source_list_key(sources: list[Path]) -> str:
    """목록이 바뀌면 위젯을 새로 만들어 source_index 값으로 시작한다. 목록 순번이 다른 폴더를 가리키지 않게 한다."""
    return "freshness_source:" + "|".join(str(p) for p in sources)


def selection_key(source: FreshnessSource) -> str:
    """목록 끝이 바뀌면 위젯을 최신 기본값으로 다시 시작한다."""
    return f"freshness_day:{source.path}:{source.dates[-1].isoformat()}"


def selection_label(value: date | datetime) -> str:
    if isinstance(value, datetime):
        at = kst(value)
        return f"{day_label(at.date())} {at:%H:%M}"
    return day_label(value)


def day_headline(doc: FreshnessFile) -> str:
    """그날 한 줄 요약. 숫자는 파일의 목록 길이 · summary 값 그대로다 (새로 판정하지 않는다)."""
    done, at = doc.summary.reflection["반영됨"], kst(doc.as_of)
    # 신호 목록은 그날까지 누적이고, 신호 없는 지식 개정(E8-13)은 세지 않는다 → 「바뀐 규칙」이 아니라 「누적 변경 신호」
    return (f"{day_label(at.date())} {at:%H:%M} 기준 · 누적 변경 신호 {len(doc.signals)}건 · "
            f"고칠 곳 {len(doc.proposals)}곳 · 반영됨 {done}곳")


def draft_copy_label(p: ChangeProposal) -> str | None:
    """초안 복사 상자 제목. 끝난 초안(반영됨 · 반영하지 않음)은 제안 당시 문구라 붙여 넣기 안내 대신
    이력으로 보인다 (#98 리뷰)."""
    if not p.proposed:
        return None
    if p.reflection.status in ("반영됨", "반영하지 않음"):
        return f"제안 당시 초안 (이력 — {p.reflection.status}, 다시 붙여 넣지 않음)"
    return "초안 복사 — 담당자가 원본에 붙여 넣는다 (에이전트는 쓰지 않음)"


def knowledge_label(k: KnowledgeRef | None) -> str:
    if k is None:
        return "연결된 지식 없음"
    until = f"{k.effective_to:%Y-%m-%d} 전까지" if k.effective_to else "지금까지"
    return f"{k.doc_id} {k.version} ({k.effective_from:%Y-%m-%d} 부터 {until})"


def signal_label(s: ChangeSignal) -> str:
    who = f" · {s.actor}" if s.actor else ""
    return f"{kst(s.ts):%m-%d %H:%M} · {CHANNEL_LABELS.get(s.channel, s.channel)} · {s.title or s.kind}{who}"


def check_text(c: ReflectionCheck) -> str:
    """반영 확인 기준을 사람이 읽는 한 줄로 (docs/07 9절 check)."""
    if c.method == "item_presence":
        return f"{c.item_id} 항목이 {'있어야' if c.expect_present else '없어야'} 함"
    if c.method == "new_item":
        return "이전 판에 없던 항목 가운데 제목에 " + " · ".join(f"「{k}」" for k in c.keywords) + " 이 모두 든 항목이 생김"
    if c.method == "field_values":
        return f"{c.item_id} " + " · ".join(f"「{k}」= {v}" for k, v in c.fields.items())
    if c.method == "field_contains":
        return f"{c.item_id} " + " · ".join(f"「{k}」에 「{v}」 포함" for k, v in c.fields.items())
    if c.method == "template_version":
        return f"양식 판이 {c.version}"
    return f"문서에 「{c.text}」 포함"


def change_text(p: ChangeProposal) -> str:
    return p.proposed if p.proposed is not None else f"(삭제) {p.current}"


# ── 표 ────────────────────────────────────────────────────────────────

def sort_proposals(proposals: list[ChangeProposal]) -> list[ChangeProposal]:
    return sorted(proposals, key=lambda p: (REFLECTION_ORDER.index(p.reflection.status), p.proposal_id))


def filter_proposals(proposals: list[ChangeProposal], *, reflection: list[str] | None = None,
                     judgement: list[str] | None = None,
                     owners: list[str] | None = None, sources: list[str] | None = None,
                     ops: list[str] | None = None, only_retro: bool = False) -> list[ChangeProposal]:
    """걸러 보기. 빈 목록 · None 은 '전부'."""
    return [p for p in proposals
            if (not reflection or p.reflection.status in reflection)
            and (not judgement or p.judgement in judgement)
            and (not owners or p.target.owner in owners)
            and (not sources or p.source.doc_id in sources)
            and (not ops or p.op in ops)
            and (not only_retro or bool(p.retro))]


def proposal_rows(proposals: list[ChangeProposal]) -> list[dict]:
    """고칠 곳 표 한 줄 = 제안 하나. 값은 파일 그대로."""
    return [{
        "위치": where(p),
        "변경": OP_LABELS[p.op],
        "고칠 사람": p.target.owner,
        "바뀐 규칙": p.source.doc_id,
        "바꿀 내용": change_text(p),
        "판정": p.judgement,
        "반영 확인": p.reflection.status,
        "확인한 날": fmt_date(p.reflection.checked_on),
        "소급": f"{len(p.retro)}명" if p.retro else "",
        "근거": len(p.evidence_refs),
    } for p in proposals]


def retro_units(rows: list[dict]) -> str:
    """소급 표의 단위: 입사자 수 · 항목 수 (한 줄 = 입사자 한 명의 항목 하나). 파일 값을 세기만 한다."""
    return f"{len({r['입사자'] for r in rows})}명 · {len(rows)}건"


def retro_rows(proposals: list[ChangeProposal], progress: dict[tuple[str, str], str] | None = None) -> list[dict]:
    """소급 대상을 입사자 · 항목 단위로 펼친다. progress 는 같은 날 status.json 의 항목 상태 (있으면 붙인다)."""
    progress = progress or {}
    rows = [{
        "입사자": f"{r.name} ({r.case_id})",
        "항목": r.item_id or "(새 항목, 번호 전)",
        "체크리스트 반영": r.status,
        "기한": fmt_date(r.due) or "미정",
        "이유": r.reason or "",
        "진행 (온보딩 상태)": progress.get((r.case_id, r.item_id), "") if r.item_id else "",
        "제안": where(p),
        "근거": " · ".join(r.evidence_refs),
    } for p in proposals for r in p.retro]
    return sorted(rows, key=lambda x: (x["입사자"], x["항목"]))


def case_progress(src: "FreshnessSource", day: date | datetime,
                  allowed: tuple[Path, ...] = ALLOWED_DIRS) -> dict[tuple[str, str], str]:
    """같은 판정기 폴더 · 같은 날 status.json 의 항목 상태를 (case_id, item_id) 로. 없으면 빈 dict.

    status.json 의 as_of · runner 가 그날 freshness.json 과 다르면 ValueError (잇지 않는다).
    판정하지 않는다: status.json 에 적힌 status · due 를 그대로 옮긴다."""
    if src.path is None:
        status = (src.status_days or {}).get(day)
        if status is None:
            return {}
    else:
        if src.kind == "live" or not src.path.is_dir():
            return {}
        path = status_path(day, src.path)
        if not path.exists():
            return {}
        status = StatusFile.model_validate_json(safe_input_path(path, allowed).read_text(encoding="utf-8"))
    doc = src.days[day]
    # 같은 폴더 · 같은 날 이름이어도 내용이 다른 실행일 수 있다: 기준 시각 · 판정기가 같을 때만 잇는다 (#57 리뷰)
    if kst_date(status.as_of) != day or status.as_of != doc.as_of or status.runner != doc.runner:
        raise ValueError(f"status.json 이 이 최신화 결과와 다른 실행입니다 (status {kst(status.as_of):%Y-%m-%d %H:%M}"
                         f" · {status.runner} ↔ 최신화 {kst(doc.as_of):%Y-%m-%d %H:%M} · {doc.runner})")
    return {(c.case_id, i.item_id): i.status + (f" · 기한 {fmt_date(i.due)}" if i.due else "")
            for c in status.cases for i in c.items}


def timeline(src: FreshnessSource, proposal_id: str) -> list[dict]:
    """선택 단위마다 반영 확인 값. 실조회는 시각을 표시하고 값이 바뀐 실행만 남긴다."""
    rows: list[dict] = []
    for day in src.dates:
        p = next((x for x in src.days[day].proposals if x.proposal_id == proposal_id), None)
        if p is None:
            continue
        row = {"날짜": selection_label(day) if src.kind == "live" else fmt_date(day),
               "반영 확인": p.reflection.status, "판정": p.judgement,
               "원본에서 본 값": p.reflection.observed or ""}
        if not rows or (rows[-1]["반영 확인"], rows[-1]["판정"]) != (row["반영 확인"], row["판정"]):
            rows.append(row)
    return rows
