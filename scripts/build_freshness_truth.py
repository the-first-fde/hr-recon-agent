"""데이터팩 온보딩 04(체크리스트 변경 기록) → 최신화 채점 정답 JSON. 백로그: E8-08 (박정현).

python scripts/build_freshness_truth.py [--src 파일] [--out 파일] [--supplement 폴더]

- 2절 「변경 목록」 표의 한 줄 = 고칠 곳 하나 (양식 onboarding-checklist).
  「변경 후」 칸(after)은 번호가 아직 없는 새 항목 제안을 내용으로 짝지을 때 쓴다 (채점기 핵심어 비교).
  근거 칸에 날짜가 있는 줄(「총무 절차 변경 (2026-08-27 공지)」)만 지식 변경으로 본다.
  날짜가 없는 줄(v3.1 ON-24 「첫날 권한 누락」)은 체크리스트 안에서 생긴 일이라 범위 밖으로 남긴다.
- 소급 대상: 3 · 4절 「진행 중인 입사자 반영」 문단의 이름 × 그 판에서 추가된 항목.
- 반영 확인 정답: 양식 줄은 그 판이 나온 날부터 반영됨. 규정 페이지는 4절 「남은 문제」가
  「노션 규정 페이지로 옮기는 일은 아직 하지 않았습니다」이면 남음.
- --supplement 를 주면 보충 13 2-2 의 온보딩 페이지 양식(원본 · 수정 기록 없음)을 정답 「확인 필요」로 더한다.

결과는 data/ground_truth/ (로컬 전용, 커밋하지 않음). 채점은 eval/freshness_score.py 가 읽는다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GLOB = "data/raw/**/04_*변경기록*.md"
DEFAULT_OUT = ROOT / "data/ground_truth/freshness_truth.json"
CHECKLIST = "onboarding-checklist"
RULE_PAGE = "security-training-page"
PAGE_TEMPLATE = "onboarding-page-template"
OPS = {"추가": "add", "수정": "modify", "삭제": "remove"}
BASIS_DATE = re.compile(r"\((\d{4}-\d{2}-\d{2})")
RULE_PAGE_NOT_MOVED = "노션 규정 페이지로 옮기는 일은 아직 하지 않았습니다"


def _sections(text: str) -> dict[str, str]:
    """'## 2. 변경 목록' → {'2': 본문}."""
    parts: dict[str, str] = {}
    key = None
    for line in text.splitlines():
        m = re.match(r"##\s+(\d+)\.", line)
        if m:
            key = m.group(1)
            parts[key] = ""
        elif key is not None:
            parts[key] += line + "\n"
    return parts


def _table(body: str) -> list[dict[str, str]]:
    rows = [line for line in body.splitlines() if line.startswith("|")]
    if len(rows) < 3:
        raise ValueError("변경 목록 표가 없음")
    head = [c.strip() for c in rows[0].strip("|").split("|")]
    return [dict(zip(head, (c.strip() for c in row.strip("|").split("|")))) for row in rows[2:]]


def _retro_name(body: str) -> str:
    """「적용 대상은 이름 한 명」 또는 「이름에게 소급 적용」. 정규식 대신 나눠 읽는다 (Sonar S8786)."""
    _, sep, tail = body.partition("적용 대상은 ")
    words = tail.split()
    if sep and words[1:2] == ["한"]:
        return words[0]
    head, sep, _ = body.partition("에게 소급 적용")
    if sep and head.split():
        return head.split()[-1]
    raise ValueError("「진행 중인 입사자 반영」에서 소급 대상 이름을 찾지 못함")


def _inside(path: Path, *roots: Path) -> Path:
    """링크를 풀어 저장소의 허용 폴더 안인지 본다. 밖이면 ValueError (Sonar S8707, mapper_eval 과 같은 방식)."""
    resolved = path.resolve()
    if resolved.is_symlink():
        raise ValueError("unresolved_symlink")
    if not any(resolved.is_relative_to(root.resolve()) for root in roots):
        raise ValueError("path_outside_repo_data")
    return resolved


def parse(text: str) -> dict:
    sections = _sections(text)
    changes = []
    for row in _table(sections["2"]):
        basis = BASIS_DATE.search(row["근거"])
        changes.append({
            "version": row["판"], "date": row["날짜"], "doc_id": CHECKLIST,
            "item_id": row["항목 ID"], "op": OPS[row["변경"]], "basis": row["근거"], "after": row["변경 후"],
            "basis_date": basis.group(1) if basis else None,
            "in_scope": basis is not None, "reflection": "반영됨"})
    cases = {"3": "v3.1", "4": "v3.2"}
    retro = []
    for section, version in cases.items():
        name = _retro_name(sections[section])
        for c in changes:
            if c["version"] == version and c["op"] == "add" and c["in_scope"]:
                retro.append({"version": version, "basis_date": c["basis_date"], "name": name,
                              "item_id": c["item_id"]})
    targets = []
    if RULE_PAGE_NOT_MOVED in sections["4"]:
        v32 = next(c for c in changes if c["version"] == "v3.2" and c["in_scope"])
        targets.append({"version": "v3.2", "basis_date": v32["basis_date"], "doc_id": RULE_PAGE,
                        "reflection": "남음", "source": "04 4절 남은 문제"})
    return {"changes": changes, "retro": retro, "targets": targets}


def add_supplement(truth: dict, folder: Path) -> dict:
    """보충 13(함께 고치는 문서)이 있을 때만 온보딩 페이지 양식을 더한다. 원본이 없어 정답도 확인 필요."""
    if not list(folder.glob("13_*")):
        raise FileNotFoundError("보충 13 이 없음")
    v32 = next(c for c in truth["changes"] if c["version"] == "v3.2" and c["in_scope"])
    truth["targets"].append({"version": "v3.2", "basis_date": v32["basis_date"], "doc_id": PAGE_TEMPLATE,
                             "reflection": "확인 필요", "source": "보충 13 2-2 (원본 · 수정 기록 없음)"})
    return truth


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", type=Path, help="04 변경 기록 (data/raw 아래)")
    ap.add_argument("--out", type=Path, help="정답 JSON (data/ground_truth 아래, 기본 freshness_truth.json)")
    ap.add_argument("--supplement", type=Path, help="보충 자료 폴더 (data/raw 아래, 예: data/raw/보충)")
    args = ap.parse_args(argv)
    raw, truth_dir = ROOT / "data" / "raw", ROOT / "data" / "ground_truth"
    try:
        src = args.src or next(iter(sorted(ROOT.glob(DEFAULT_GLOB))), None)
        src = _inside(src, raw) if src is not None else None
        out = _inside(args.out or truth_dir / DEFAULT_OUT.name, truth_dir)
        supplement = _inside(args.supplement, raw) if args.supplement is not None else None
    except (OSError, ValueError):
        print("invalid_path: --src · --supplement 는 data/raw, --out 은 data/ground_truth 아래", file=sys.stderr)
        return 1
    if src is None or not src.exists():
        print("04 변경 기록이 없습니다 (data/raw/02_온보딩/04_*)", file=sys.stderr)
        return 1
    truth = parse(src.read_text(encoding="utf-8"))
    if supplement is not None:
        truth = add_supplement(truth, supplement)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(truth, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    scope = [c for c in truth["changes"] if c["in_scope"]]
    print(f"고칠 곳 {len(scope)} (범위 밖 {len(truth['changes']) - len(scope)}) · 다른 문서 {len(truth['targets'])}"
          f" · 소급 {len(truth['retro'])} → {out.relative_to(ROOT.resolve()).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
