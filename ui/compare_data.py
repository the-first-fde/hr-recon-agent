"""시연 모드 비교 화면(ui/compare_page.py)의 데이터: 채다온(데이터팩)과 정상 비교 케이스(합성 가명 하윤슬, E1-06)의
온보딩 상태를 같은 날로 나란히. 백로그: E7-06. 시연 모드를 켰을 때만 메뉴에 보인다 — 합성 기준선을 엔진 결과와 섞지 않게.

원칙 (ADR-005 · docs/07 1절): 판정 · 집계를 하지 않는다. 상태 · 불일치 · summary 는 각 리플레이의 status.json 값을
그대로 쓴다. 여기서는 읽기 · 검증 · 같은 날 고르기 · 비교 조건(기준 시각 · 판정기 · 규칙 판) 확인 · 항목 ID 로
나란히 놓기 · 표시용 문자열만 한다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from recon.clock import kst_date
from recon.output import CaseStatus, ItemStatus, StatusFile, status_path
from ui.freshness_data import day_label
from ui.viewer_data import (ACTION_LABELS, ALLOWED_DIRS, GRADE_LABELS, REPLAY_ROOT, RUNNER_LABELS, checkbox_label,
                             evidence_rows, fmt_date, kst, safe_input_path)

# 코드가 정한 폴더만 비교한다 (경로를 입력받지 않음). 하윤슬은 규칙에서 합성한 기준선이라 엔진 성능이 아니다 (E1-06)
COMPARE_RUNS: tuple[tuple[str, Path], ...] = (
    ("데이터팩 사례", REPLAY_ROOT / "pipeline"),
    ("정상 비교 (합성)", REPLAY_ROOT / "normal"),
)
MISSING = "-"
EXPECTED_RUNNER = "pipeline"     # 두 쪽 다 엔진 결과여야 「같은 엔진」 비교다 (baseline · sample 은 비교하지 않음)
# 체크박스 ☑/☐ 만으로는 드러나지 않는 상태 (늦었는지 · 기한을 넘겼는지 · 하는 중인지). 값 비교만, 판정은 엔진이 했다
HIDDEN_BY_CHECKBOX = ("늦게 완료", "지연", "진행 중")
TRAIL_COLUMNS = ("시각", "등급", "역할", "채널", "제목", "누가", "참조")


@dataclass(frozen=True)
class Run:
    label: str
    path: Path | None
    days: dict[date, StatusFile]

    @property
    def dates(self) -> list[date]:
        return sorted(self.days)


def api_runs(pair: dict[str, StatusFile]) -> list[Run]:
    return [Run(label, None, {kst_date(pair[name].as_of): pair[name]})
            for name, label in (("pipeline", "데이터팩 사례"), ("normal", "정상 비교 (합성)"))]


def available_runs(runs: tuple[tuple[str, Path], ...] = COMPARE_RUNS) -> list[tuple[str, Path]]:
    return [(label, path) for label, path in runs if path.is_dir() and any(path.glob("*/status.json"))]


def load_run(label: str, path: Path, allowed: tuple[Path, ...] = ALLOWED_DIRS) -> Run:
    """폴더 아래 날짜별 status.json 전부를 계약 모델로 검증해 읽는다. 폴더 날짜와 as_of(KST)가 다르면 ValueError."""
    days: dict[date, StatusFile] = {}
    for f in sorted(path.glob("*/status.json")):
        doc = StatusFile.model_validate_json(safe_input_path(f, allowed).read_text(encoding="utf-8"))
        day = kst_date(doc.as_of)
        if status_path(day, path) != f:
            raise ValueError(f"폴더 날짜와 as_of 가 다릅니다: {f}")
        days[day] = doc
    if not days:
        raise ValueError(f"status.json 이 없습니다: {path}")
    return Run(label, path, days)


def common_dates(runs: list[Run]) -> list[date]:
    if not runs:
        return []
    shared = set(runs[0].days)
    for run in runs[1:]:
        shared &= set(run.days)
    return sorted(shared)


def first_case(status_file: StatusFile) -> CaseStatus | None:
    """리플레이 한 번 = 입사자 한 명 (MockCollector). 케이스 ID 순 첫 케이스."""
    return min(status_file.cases, key=lambda c: c.case_id, default=None)


def as_of_label(status_file: StatusFile) -> str:
    """기준 시각 한 줄: 11-23 (월) 18:00 기준 (KST). 숫자는 카드 지표가 보여 주므로 여기 넣지 않는다."""
    at = kst(status_file.as_of)
    return f"{day_label(at.date())} {at:%H:%M} 기준"


def condition_problems(docs: list[tuple[str, StatusFile]]) -> list[str]:
    """나란히 보기 전에 확인할 비교 조건. 같은 순간(as_of) · 둘 다 엔진 결과 · 같은 규칙 판이 아니면 다른 점을 돌려준다.
    날짜(폴더)만 같고 시각(--at) · 판정기(--runner) · 규칙이 다른 결과를 같은 조건으로 보이지 않게 (#105 리뷰)."""
    problems = []
    for label, doc in docs:
        if doc.runner != EXPECTED_RUNNER:
            problems.append(f"{label}: 판정기가 {RUNNER_LABELS[doc.runner]} 입니다 (엔진 결과만 비교)")
    if len({doc.as_of for _, doc in docs}) > 1:
        problems.append("기준 시각이 다릅니다: " + " · ".join(f"{label} {kst(doc.as_of):%m-%d %H:%M}" for label, doc in docs))
    if len({doc.rules_version for _, doc in docs}) > 1:
        problems.append("규칙 판이 다릅니다: " + " · ".join(f"{label} {doc.rules_version}" for label, doc in docs))
    return problems


def condition_label(doc: StatusFile) -> str:
    """확인을 통과한 공통 조건 한 줄: 11-23 (월) 18:00 기준 · 엔진 결과 · 규칙 <판>. 값은 파일 그대로."""
    return f"{as_of_label(doc)} · {RUNNER_LABELS[doc.runner]} · 규칙 {doc.rules_version}"


def filled_columns(rows: list[dict]) -> list[str]:
    """표시용: 모든 줄이 빈 칸인 열(예: 불일치가 하나도 없는 쪽)을 뺀 열 이름. 값은 바꾸지 않는다."""
    return [c for c in (rows[0] if rows else {}) if any(r[c] != "" for r in rows)]


def _cell(item: ItemStatus | None) -> tuple[str, str]:
    if item is None:
        return MISSING, ""
    return item.status, " · ".join(item.mismatch)


def compare_rows(left: CaseStatus, right: CaseStatus, *, only_different: bool = False) -> list[dict]:
    """항목 ID 로 나란히. 한쪽에만 있는 항목(그날 양식에 없음)은 「-」. 「다른 것만」은 상태 · 불일치 글자가 다른 줄."""
    a = {i.item_id: i for i in left.items}
    b = {i.item_id: i for i in right.items}
    rows = []
    for item_id in sorted(a.keys() | b.keys()):
        la, ra = a.get(item_id), b.get(item_id)
        (ls, lm), (rs, rm) = _cell(la), _cell(ra)
        if only_different and (ls, lm) == (rs, rm):
            continue
        base = la or ra
        rows.append({                     # 상태 두 칸을 앞에: 화면 폭이 좁아도 차이가 먼저 보이게
            "항목": item_id, f"{left.name} 상태": ls, f"{right.name} 상태": rs,
            f"{left.name} 불일치": lm, f"{right.name} 불일치": rm, "이름": base.title, "단계": base.phase,
        })
    return rows


def checkbox_gap_rows(case: CaseStatus) -> list[dict]:
    """체크박스로는 안 보이는 항목: 상태가 늦게 완료 · 지연 · 진행 중이거나 불일치가 있는 것. 값은 파일 그대로."""
    return [{
        "항목": i.item_id, "체크박스": checkbox_label(i), "파파라치": i.status, "불일치": " · ".join(i.mismatch),
        "기한": fmt_date(i.due), "완료일": fmt_date(i.completed_on),
        "근거": " · ".join(sorted({GRADE_LABELS[e.grade] for e in i.evidence if e.role == "done"})),
        "이름": i.title,
    } for i in case.items if i.status in HIDDEN_BY_CHECKBOX or i.mismatch]


def find_item(case: CaseStatus, item_id: str) -> ItemStatus | None:
    return next((i for i in case.items if i.item_id == item_id), None)


def trail_rows(item: ItemStatus) -> list[dict]:
    """증거 따라가기: 상태 화면의 근거 표(evidence_rows)에서 영상에 보일 칸만. 시각 순은 파일 순서 그대로."""
    return [{k: row[k] for k in TRAIL_COLUMNS} for row in evidence_rows(item)]


def ask_drafts(case: CaseStatus) -> list[dict]:
    """확인 요청 초안 카드: 항목의 suggestions 를 그대로. 받는 사람이 없으면 항목 담당.
    본문은 엔진이 쓴 text 그대로이고 화면은 문장을 만들지 않는다. template 은 본문이 아니라 템플릿 ID 라 따로 둔다
    (docs/07 · 상태 화면과 같음, #105 리뷰). 보내는 기능은 없다 (CLAUDE.md 7)."""
    return [{
        "item_id": i.item_id, "title": i.title, "to": s.target or i.owner, "action": ACTION_LABELS[s.action],
        "body": s.text, "template": s.template, "refs": [e.ref for e in i.evidence], "mismatch": list(i.mismatch),
    } for i in case.items for s in i.suggestions]
