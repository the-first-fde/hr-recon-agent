"""데이터팩 온보딩 03(채다온 체크리스트 상태 표) → 정답 CSV. 백로그: E1-05.

python scripts/build_ground_truth.py [--src 파일] [--out 파일]

- 4절 「시점별 전체 표」의 56행을 읽는다.
- 2절 「한눈에 보기」의 상태별 개수와 맞는지 검사한다.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

YEAR = 2026
DEFAULT_GLOB = "data/raw/**/03_*채다온*.md"
DEFAULT_OUT = Path("data/ground_truth/chae_daon_2026-11-23.csv")


def to_date(cell: str) -> str:
    """'08-12(수)' · '08-12' → '2026-08-12'. 빈칸은 ''."""
    m = re.match(r"\s*(\d{2})-(\d{2})", cell)
    return f"{YEAR}-{m.group(1)}-{m.group(2)}" if m else ""


def split_owner(cell: str) -> tuple[str, str]:
    """'인사 (+입사자 · 리더)' → ('인사', '입사자 · 리더')."""
    m = re.match(r"\s*([^(]+?)\s*(?:\(\+(.*)\))?\s*$", cell)
    return (m.group(1), m.group(2) or "") if m else (cell.strip(), "")


def parse(text: str) -> tuple[list[dict], dict[str, int]]:
    rows: list[dict] = []
    summary: dict[str, int] = {}
    section = None
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:5]
            continue
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if section == "2." and len(cells) == 2 and cells[1].isdigit() and cells[0] != "합계":
            summary[cells[0]] = int(cells[1])
        if section == "4." and cells and cells[0].startswith("ON-"):
            item_id, title, owner_cell, due, status, done_on, note = (cells + [""] * 7)[:7]
            owner, with_ = split_owner(owner_cell)
            rows.append({
                "item_id": item_id, "title": title, "owner": owner, "with": with_,
                "due": to_date(due), "status": status, "completed_on": to_date(done_on), "note": note,
            })
    return rows, summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    src = args.src or next(iter(sorted(Path(".").glob(DEFAULT_GLOB))), None)
    if src is None or not src.exists():
        print(f"원본을 찾지 못함: {args.src or DEFAULT_GLOB} (data/README.md 참고)", file=sys.stderr)
        return 1

    rows, summary = parse(src.read_text(encoding="utf-8"))
    counts = Counter(r["status"] for r in rows)
    ok = len(rows) == 56 and (not summary or dict(counts) == summary)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["item_id"])
        w.writeheader()
        w.writerows(rows)

    print(f"{len(rows)}행 → {args.out}")
    for status, n in sorted(counts.items(), key=lambda x: -x[1]):
        expect = summary.get(status, "?")
        print(f"  {status:<10} {n:>3}  (03 요약: {expect})")
    if not ok:
        print("⚠ 56행이 아니거나 03 요약 표와 개수가 다름", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
