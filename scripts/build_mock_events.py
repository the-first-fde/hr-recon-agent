"""데이터팩 05(채다온 업무 흐름) → 리플레이 입력 데이터. 백로그 E1-02 ~ E1-04.

python scripts/build_mock_events.py

입력 (data/raw/02_온보딩/):
  03_*채다온*.md   1절 입사자 정보 → cases.json, 4절 완료일 → checklist.jsonl
  05_*.md          3~8절 표 → events.jsonl (11-23 18:00 이전, 「예정」 제외)

출력 (data/mock/, 커밋하지 않음):
  cases.json          케이스 정보
  events.jsonl        에이전트가 볼 수 있는 이벤트 = 05 파싱 + 보충(SUPPLEMENTS)
  distractors.jsonl   헷갈리는 가짜 이벤트 (오탐 M5 측정용)
  checklist.jsonl     원래 체크박스가 실제로 체크된 날
  labels.jsonl        이벤트 ref → 관련 항목 ID. ⚠ 평가 · 디버깅 전용. 엔진 입력으로 쓰지 않는다
  unobservable.jsonl  흔적이 남지 않는 05 줄 (대면 · 전화 · 인사 담당자가 없는 스페이스 등) + 개인 메시지(S4)
  blocked_dm.jsonl    챗 개인 메시지. 수집 · 매핑 차단 검증용 fixture (docs/04 S4). 에이전트 입력이 아니다

원칙:
- 이벤트에는 정답 라벨(항목 ID · case_hint)을 넣지 않는다. 엔진이 이름 · 문맥으로 찾아야 한다.
- 05에 없는 흔적은 SUPPLEMENTS 로 보충하고 source 에 출처를 적는다.
  source 가 "03-derived" 인 것은 정답 표에서 만든 것이라, 채점 때 따로 본다 (docs/05_evaluation.md).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from recon.models import Event  # noqa: E402

KST = timezone(timedelta(hours=9))
YEAR = 2026
CUTOFF = datetime(2026, 11, 23, 18, 0, tzinfo=KST)
RAW = ROOT / "data" / "raw" / "02_온보딩"
OUT = ROOT / "data" / "mock"

# 인사 담당자가 멤버가 아닌 스페이스 → 에이전트가 볼 수 없다
INVISIBLE_SPACES = ("경영관리팀 스페이스",)
# 일어나지 않은 일을 적은 줄 → 이벤트가 아니다
NEGATIVE_MARKS = ("처리되지 않음",)


# ── 05 파싱 ────────────────────────────────────────────────


def iter_rows(text: str):
    """(절 번호, 줄 번호, {머리글: 칸}) 을 돌려준다. 3~8절 표만."""
    section, header, n = None, None, 0
    for line in text.splitlines():
        if line.startswith("## "):
            section, header, n = line[3:].split(".")[0].strip(), None, 0
            continue
        if not line.startswith("|") or section not in {"3", "4", "5", "6", "7", "8"}:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if set("".join(cells)) <= set("-: "):
            continue
        if header is None:
            header = cells
            continue
        n += 1
        yield section, n, dict(zip(header, cells))


def parse_when(section: str, cell: str) -> datetime:
    if section == "5":  # 첫날 표는 「시간」 칸만 있다
        d, rest = date(YEAR, 9, 1), cell
    else:
        m = re.match(r"(\d{2})-(\d{2})", cell)
        d, rest = date(YEAR, int(m[1]), int(m[2])), cell[m.end():]
    t = re.search(r"(\d{1,2}):(\d{2})", rest)
    if t:
        hh, mm = int(t[1]), int(t[2])
    elif "오전" in rest:
        hh, mm = 10, 0
    elif "저녁" in rest:
        hh, mm = 19, 0
    elif "뒤" in rest:
        hh, mm = 17, 0
    elif "오후" in rest:
        hh, mm = 15, 0
    else:
        hh, mm = 12, 0
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=KST)


def parse_people(cell: str) -> tuple[str | None, str | None]:
    cell = re.sub(r"\((참조|숨은 참조)[^)]*\)", "", cell).strip()
    if "→" in cell:
        a, b = cell.split("→", 1)
        return a.strip(), b.strip()
    return (cell or None), None


def quotes(text: str) -> list[str]:
    return [a or b for a, b in re.findall(r"「([^」]+)」|`([^`]+)`", text)]


def item_ids(cell: str) -> list[str]:
    ids = []
    for a, b in re.findall(r"ON-(\d{2})(?:~(\d{2}))?", cell):
        ids += [f"ON-{n:02d}" for n in range(int(a), int(b or a) + 1)]
    return ids


def expand_calendar_titles(record: str) -> list[str]:
    """`[AI 교육 1/8]` ~ `[AI 교육 8/8]` 같은 범위를 펼친다."""
    qs = quotes(record)
    m = re.search(r"`\[(.+?) (\d+)/(\d+)\]`\s*~\s*`\[\1 (\d+)/\3\]`", record)
    if m:
        name, lo, total, hi = m[1], int(m[2]), m[3], int(m[4])
        return [f"[{name} {i}/{total}]" for i in range(lo, hi + 1)]
    return qs[:1]


def row_events(section: str, n: int, row: dict) -> tuple[list[dict], str | None]:
    """05의 한 줄 → 이벤트 dict 목록. 관측할 수 없으면 ([], 이유)."""
    when = row.get("날짜") or row.get("시간") or ""
    what = row.get("무엇", "")
    people = row.get("누가 → 누구") or row.get("누가") or ""
    chan = row.get("채널", "")
    record = row.get("제목 · 기록", "")
    state = row.get("상태", "")

    if state.startswith("예정"):
        return [], "future"
    if any(m in record for m in NEGATIVE_MARKS):
        return [], "did_not_happen"
    if any(s in chan for s in INVISIBLE_SPACES):
        return [], "invisible_space"

    ts = parse_when(section, when)
    actor, target = parse_people(people)
    space = re.search(r"\(([^)]*스페이스)\)", chan)
    tokens = [t.strip() for t in re.sub(r"\([^)]*\)", "", chan).split("·")]
    qs = quotes(record)
    base = {"actor": actor, "target": target, "source": f"05#{section}"}
    out: list[dict] = []

    for tok in tokens:
        if tok == "메일":
            kind = "sent" if (actor or "").startswith("인사 담당자") else "received"
            # 메일 제목은 「」 안의 문구. 제목 꼴([..] · Re:)이 여럿이면 메일 여러 통 (11-16 줄)
            brs = re.findall(r"「([^」]+)」", record)
            subjects = [q for q in brs if re.match(r"\[|Re:", q)] or brs[:1] or [what]
            for s in subjects:
                out.append({**base, "ts": ts, "channel": "gmail", "kind": kind, "title": s, "text": None})
        elif tok.startswith("전자서명"):
            out.append({**base, "ts": ts, "channel": "gmail", "kind": "esign_notice",
                        "actor": "전자서명 서비스", "title": f"[전자서명] {what}", "text": None})
        elif tok == "챗":
            if re.search(r"스페이스.*초대|초대.*스페이스", record):
                kind = "space_member_added"
            elif space:
                kind = "space_post"
            else:
                kind = "dm"
            tgt = space[1].replace(" 스페이스", "") if space else target
            # 메시지 원문(「」)이 없으면 서술 기록 대신 「무엇」만 둔다 (서술문을 메시지로 오인하지 않게)
            out.append({**base, "ts": ts, "channel": "chat", "kind": kind, "target": tgt,
                        "title": None, "text": (qs[0] if qs else what)})
        elif tok == "캘린더":
            has_title = "`" in record
            if "불참" in what:
                kind, at = "declined", ts
            elif "등록" in what or (not has_title and re.search(r"안내|초대", what)):
                kind, at = "event_created", ts
            else:
                kind, at = "event_ended", ts + timedelta(hours=1)
            titles = expand_calendar_titles(record) or [what]
            for t in titles:
                out.append({**base, "ts": at, "channel": "calendar", "kind": kind, "title": t,
                            "text": f"참석: {people}"})
        elif tok in ("노션", "노션 폼"):
            if tok == "노션 폼":
                kind = "form_submission"
            elif "온보딩 페이지" in chan:
                kind = "page_checkbox"
            elif re.search(r"작성|열기|생성", what) and any("페이지" in q for q in qs):
                kind = "page_created"
            else:
                kind = "db_field_set"
            out.append({**base, "ts": ts, "channel": "notion", "kind": kind,
                        "title": qs[0] if qs else what, "text": record or None})
        elif tok == "구글 폼":
            # 05의 폼 줄은 "마감 · 1명 회신" 같은 상황 기록이라 응답 한 건이 아니다. 실제 응답은 보충 이벤트로 넣는다
            out.append({**base, "ts": ts, "channel": "form", "kind": "status_note", "title": what, "text": record})
        elif tok in ("드라이브", "시트"):
            out.append({**base, "ts": ts, "channel": "drive", "kind": "file_created" if tok == "드라이브" else "sheet_row_added",
                        "title": what, "text": record})
        # 대면 · 전화 · 문서 · 근태 앱 · 가상 오피스 · 메일 검색 · '-' → 흔적 없음

    # 같은 줄에서 같은 채널 · 종류 · 제목이 겹치면 하나만
    seen, uniq = set(), []
    for e in out:
        key = (e["channel"], e["kind"], e["title"], e["ts"])
        if key not in seen:
            seen.add(key)
            uniq.append(e)
    return uniq, (None if uniq else "no_trace")


# ── 05에 없는 흔적 보충 ─────────────────────────────────────
# (ts, channel, kind, actor, target, title, text, source, 관련 항목)

def _s(ts, channel, kind, actor, target, title, text, source, items):
    return {"ts": datetime.fromisoformat(ts).replace(tzinfo=KST), "channel": channel, "kind": kind,
            "actor": actor, "target": target, "title": title, "text": text, "source": source, "items": items}


SUPPLEMENTS = [
    # 입사자 DB — 01 0절 샘플: 08-12 입력, 버디는 08-27
    *[_s("2026-08-12T14:00", "notion", "db_field_set", "인사 담당자", None, f"입사자DB.{f}", None, "01#0", ["ON-01", "ON-02"])
      for f in ["직무", "소속", "리더", "입사일", "고용 형태", "수습 기간 · 종료일", "근무 형태", "경력 구분", "노트북 지급 여부"]],
    _s("2026-08-27T16:00", "notion", "db_field_set", "인사 담당자", None, "입사자DB.버디", "류하은", "01#0", ["ON-04"]),
    # 계정 · 장비 요청 DB — 01 2절 샘플, 05 3 · 4절
    _s("2026-08-12T19:10", "notion", "db_row_created", "남궁별", None, "계정·장비요청DB", "사용자=채다온 · 인사근거=입사 · 신청구분=신규", "01#2", ["ON-03"]),
    _s("2026-08-12T19:10", "notion", "db_field_set", "남궁별", None, "계정·장비요청DB.진행현황", "진행 중", "01#2 (중간값 추정)", ["ON-03"]),
    _s("2026-08-28T11:00", "notion", "db_field_set", "남궁별", None, "계정·장비요청DB.진행현황", "처리완료", "05#4", ["ON-12"]),
    _s("2026-08-28T11:00", "notion", "db_field_set", "남궁별", None, "계정·장비요청DB.신청 계정(ID)", "(입력됨)", "01#2", ["ON-12"]),
    # 합류 정보 · 서류 제출 DB — 01 1절 샘플 (파일 칸은 비었는지만 본다)
    *[_s("2026-08-21T14:32", "notion", "db_field_set", "채다온", None, f"제출폼DB.{f}", "파일 1개", "01#1", [i])
      for f, i in [("신분증 사본", "ON-06"), ("급여용 통장 사본", "ON-06"), ("최종 학위 증명서", "ON-06"),
                   ("건강보험 자격득실 확인서", "ON-07")]],
    _s("2026-08-21T16:00", "notion", "db_field_set", "인사 담당자", None, "제출폼DB.처리상태", "작업 완료", "01#1", ["ON-06"]),
    # 드라이브 · 구성원 정보 시트 — 07 4 · 5절
    *[_s("2026-08-21T15:30", "drive", "file_created", "인사 담당자", None, f"입사 서류/채다온/{f}", None, "07#5", [i])
      for f, i in [("채다온_신분증사본.jpg", "ON-06"), ("채다온_통장사본.pdf", "ON-06"), ("채다온_학위증명서.pdf", "ON-06"),
                   ("채다온_건강보험자격득실확인서.pdf", "ON-07")]],
    _s("2026-08-24T10:00", "drive", "file_created", "인사 담당자", None, "입사 서류/채다온/경력증명서_채다온.pdf", None, "07#5 (날짜 추정)", []),
    _s("2026-08-24T10:00", "drive", "file_created", "인사 담당자", None, "입사 서류/채다온/증명사진.jpg", None, "07#5 (날짜 추정)", []),
    _s("2026-08-21T15:40", "drive", "sheet_row_added", "인사 담당자", None, "구성원 정보.채다온", None, "07#4", ["ON-39"]),
    # 온보딩 페이지 — 05 4 · 5 · 6 · 7절
    _s("2026-09-01T11:30", "notion", "page_checkbox", "채다온", None, "채다온님 온보딩 페이지.업무 도구",
       "2단계 인증 · 메일 서명 · 프로필 사진 · 화상회의 배경 · 가상 오피스 체크. PC 보안 프로그램 줄은 비어 있음", "05#5", ["ON-31"]),
    _s("2026-09-04T17:00", "notion", "page_block_filled", "오태경", None, "채다온님 온보딩 페이지.첫 주 목표", None, "05#6", ["ON-09"]),
    _s("2026-09-11T17:00", "notion", "page_checkbox", "채다온", None, "채다온님 온보딩 페이지.규정 읽기", "근태 · 휴가 · 복리후생", "05#7", ["ON-46"]),
    _s("2026-09-04T12:00", "notion", "page_checkbox", "채다온", None, "채다온님 온보딩 페이지.건강보험 피부양자", None, "03-derived", ["ON-44"]),
    _s("2026-09-04T15:00", "notion", "page_created", "채다온", None, "채다온 프로필", None, "05#6", ["ON-45"]),
    _s("2026-09-04T11:00", "notion", "page_edited", "인사 담당자", None, "전사 위키.조직도", "채다온 추가", "05#6", ["ON-39"]),
    _s("2026-09-04T11:00", "notion", "page_edited", "인사 담당자", None, "전사 위키.구성원 연락처", "채다온 추가", "05#6", ["ON-39"]),
    # 구글 챗 — 05 5 · 6절 (스페이스 4곳은 08 · 02 양식 ON-23 완료 기준)
    *[_s("2026-09-01T09:50", "chat", "space_member_added", "인사 담당자", sp, None, "채다온", "05#5", ["ON-23"])
      for sp in ["전사", "일일 업무 공유", "부재 및 외근 공유", "입사자 온보딩"]],
    _s("2026-09-01T14:45", "chat", "space_reply", "채다온", "전사", None, "안녕하세요, 교육운영팀에 합류한 채다온입니다. 잘 부탁드립니다!", "05#5 (문구 추정)", ["ON-35"]),
    _s("2026-09-01T17:40", "chat", "space_post", "채다온", "입사자 온보딩", None, "팀 업무 페이지가 열리지 않습니다", "05#5 · 03#3", ["ON-36", "ON-24"]),
    _s("2026-09-02T10:40", "chat", "dm", "오태경", "인사 담당자", None, "팀 페이지 권한 드렸습니다", "05#6 (문구 추정)", ["ON-24"]),
    # 수습 동료 평가 — 05 8절 (1명 회신)
    _s("2026-11-20T15:00", "form", "response", "류하은", None, "동료 평가 (채다온)", None, "05#8", ["ON-53"]),
]

# ── 헷갈리는 가짜 이벤트 (오탐 측정) ───────────────────────────
DISTRACTORS = [
    _s("2026-08-20T11:00", "calendar", "event_ended", "오태경", None, "[1:1] 오태경 · 국태린", "참석: 오태경 · 국태린", "synthetic", []),
    _s("2026-09-08T13:00", "calendar", "event_created", "인사 담당자", None, "[수습] 국태린 · 3주 차 발표", None, "synthetic", []),
    _s("2026-09-15T09:10", "chat", "space_post", "구성원", "전사", None, "다음 주 목요일 사무실 출근일에 회의실 예약했어요", "synthetic", []),
    _s("2026-10-01T10:00", "gmail", "sent", "인사 담당자", "남궁별", "[4대보험] 9/30 퇴사자 상실 신고 정보 전달", None, "synthetic", []),
    _s("2026-10-02T14:00", "chat", "dm", "남궁별", "인사 담당자", None, "신고 완료했습니다", "synthetic", []),
    _s("2026-10-05T10:20", "chat", "space_post", "인서후", "입사자 온보딩", None, "원천징수 영수증은 이번 주에 보내드릴게요", "synthetic", []),
    _s("2026-10-20T16:00", "drive", "file_created", "인사 담당자", None, "입사 서류/인서후/인서후_건강보험자격득실확인서_v2.pdf", None, "synthetic", []),
]

# 「다시 확인 후 완료」 3건의 실제 체크일 (03 3절)
RECHECK_CHECKED_ON = {"ON-15": "2026-09-03", "ON-24": "2026-09-02", "ON-38": "2026-09-14"}


# ── 03 파싱 (케이스 · 체크박스) ───────────────────────────────


def parse_case(text: str) -> dict:
    kv = {}
    section = None
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:5]
        elif section == "1." and line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) == 2 and cells[0] not in {"항목", "---"} and not set(cells[0]) <= set("-"):
                kv[cells[0]] = cells[1]

    def d(key):
        m = re.search(r"(\d{4}-\d{2}-\d{2})", kv[key])
        return m[1]

    name, case_id = re.match(r"(\S+)\s*\((E-\d+)\)", kv["입사자"]).groups()
    leader = re.search(r"(?:본부장|팀장)\s*([가-힣]{2,4})", kv["리더"])[1]
    buddy = re.match(r"([가-힣]{2,4})", kv["버디"])[1]
    versions = [{"from": re.search(r"(\d{4}-\d{2}-\d{2})", kv["체크리스트 판"])[1], "version": "v3"}]
    for v, md in re.findall(r"(v3\.\d)\s*\((\d{2}-\d{2})\)", kv["체크리스트 판"]):
        versions.append({"from": f"{YEAR}-{md}", "version": v})
    return {
        "case_id": case_id, "name": name,
        "confirmed_on": d("합격 확정"), "start_on": d("입사일"),
        "career": "경력" in kv["직무"], "laptop": "지급" in kv["노트북"],
        "first_office_day": d("첫 정기 사무실 출근일"),
        "leader": leader, "buddy": buddy,
        "template_version": versions[-1]["version"], "template_history": versions,
        "aliases": [f"{name}님"],
    }


def build_checklist(truth_rows: list[dict]) -> list[dict]:
    out = []
    for r in truth_rows:
        on = None
        if r["status"] in ("완료", "늦게 완료"):
            on = r["completed_on"]
        elif r["status"] == "다시 확인 후 완료":
            on = RECHECK_CHECKED_ON[r["item_id"]]
        if on:
            out.append({"ts": f"{on}T17:00:00+09:00", "item_id": r["item_id"], "checked": True, "source": "03#4"})
    return sorted(out, key=lambda x: (x["ts"], x["item_id"]))


# ── 실행 ─────────────────────────────────────────────────────


def to_event(d: dict, ref: str) -> Event:
    fields = {k: v for k, v in d.items() if k != "items"}
    return Event(ref=ref, case_hint=None, **fields)


def dump_jsonl(path: Path, rows) -> None:
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write((r.model_dump_json() if hasattr(r, "model_dump_json") else json.dumps(r, ensure_ascii=False)) + "\n")


def main() -> int:
    flow = next(iter(sorted(RAW.glob("05_*.md"))), None)
    truth_md = next(iter(sorted(RAW.glob("03_*채다온*.md"))), None)
    if not flow or not truth_md:
        print("data/raw/02_온보딩/ 에 05 · 03 원본이 필요합니다 (data/README.md)", file=sys.stderr)
        return 1

    sys.path.insert(0, str(ROOT / "scripts"))
    from build_ground_truth import parse as parse_truth  # noqa: E402

    events, labels, unobs = [], [], []
    for section, n, row in iter_rows(flow.read_text(encoding="utf-8")):
        evs, reason = row_events(section, n, row)
        items = item_ids(row.get("체크리스트", "") + " " + row.get("상태", ""))
        if reason:
            if reason != "future":
                unobs.append({"source": f"05#{section}", "row": n, "when": row.get("날짜") or row.get("시간"),
                              "what": row.get("무엇"), "channel": row.get("채널"), "reason": reason, "items": items})
            continue
        for k, e in enumerate(evs, 1):
            if e["ts"] > CUTOFF:
                continue
            ref = f"05#{section}-{n:02d}-{k}"
            events.append(to_event(e, ref))
            labels.append({"ref": ref, "items": items})

    for k, s in enumerate(SUPPLEMENTS, 1):
        ref = f"sup#{k:02d}"
        events.append(to_event(s, ref))
        labels.append({"ref": ref, "items": s["items"]})

    distractors = [to_event(s, f"dis#{k:02d}") for k, s in enumerate(DISTRACTORS, 1)]

    # docs/04 S4: 개인 메시지는 에이전트 입력에서 빼고, 차단 검증용 fixture 로만 남긴다
    blocked = [e for e in events + distractors if e.kind == "dm"]
    blocked_refs = {e.ref for e in blocked}
    label_of = {l["ref"]: l["items"] for l in labels}
    events = [e for e in events if e.ref not in blocked_refs]
    distractors = [e for e in distractors if e.ref not in blocked_refs]
    labels = [l for l in labels if l["ref"] not in blocked_refs]
    unobs += [{"source": e.ref, "row": None, "when": e.ts.isoformat(), "what": e.text, "channel": "chat",
               "reason": "개인 메시지 (S4)", "items": label_of.get(e.ref, [])} for e in blocked]
    events.sort(key=lambda e: (e.ts, e.ref))
    blocked.sort(key=lambda e: (e.ts, e.ref))

    truth_text = truth_md.read_text(encoding="utf-8")
    case = parse_case(truth_text)
    truth_rows, _ = parse_truth(truth_text)
    checklist = build_checklist(truth_rows)

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "cases.json").write_text(json.dumps([case], ensure_ascii=False, indent=2), encoding="utf-8")
    dump_jsonl(OUT / "events.jsonl", events)
    dump_jsonl(OUT / "distractors.jsonl", distractors)
    dump_jsonl(OUT / "checklist.jsonl", checklist)
    dump_jsonl(OUT / "labels.jsonl", labels)
    dump_jsonl(OUT / "unobservable.jsonl", unobs)
    dump_jsonl(OUT / "blocked_dm.jsonl", blocked)

    by_ch: dict[str, int] = {}
    for e in events:
        by_ch[e.channel] = by_ch.get(e.channel, 0) + 1
    print(f"cases.json         1 케이스 ({case['name']}, 입사 {case['start_on']}, 양식 {[v['version'] for v in case['template_history']]})")
    print(f"events.jsonl       {len(events)} 이벤트  " + " · ".join(f"{k} {v}" for k, v in sorted(by_ch.items())))
    print(f"  └ 보충           {len(SUPPLEMENTS)} (그중 03-derived {sum(s['source'] == '03-derived' for s in SUPPLEMENTS)})")
    print(f"distractors.jsonl  {len(distractors)}")
    print(f"checklist.jsonl    {len(checklist)} 체크")
    print(f"unobservable.jsonl {len(unobs)} 줄 (흔적 없음 · 개인 메시지)")
    print(f"blocked_dm.jsonl   {len(blocked)} 개인 메시지 (S4 차단 검증용, 에이전트 입력 아님)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
