"""커밋 전 개인정보 · 데이터 파일 검사 (docs/04_security.md S9).

python scripts/pii_scan.py --staged   # pre-commit 훅이 부른다: 스테이징된 파일 · 추가된 줄
python scripts/pii_scan.py --all      # 추적 중인 파일 전체
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys

BLOCKED_PATHS = re.compile(r"^(data/(?!README\.md$)(?!.*\.gitkeep$)|out/|\.env$)")
PATTERNS = {
    "휴대전화": re.compile(r"(?<!\d)01[016789]-?\d{3,4}-?\d{4}(?!\d)"),
    "주민등록번호": re.compile(r"(?<!\d)\d{6}-[1-4]\d{6}(?!\d)"),
    "이메일": re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}"),
}
EMAIL_ALLOW = re.compile(r"@(example\.(com|org)|anthropic\.com)$")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def scan_lines(path: str, lines: list[str]) -> list[str]:
    hits = []
    for n, line in enumerate(lines, 1):
        for name, pat in PATTERNS.items():
            for m in pat.finditer(line):
                if name == "이메일" and EMAIL_ALLOW.search(m.group(0)):
                    continue
                hits.append(f"{path}:{n}: {name} 패턴")
    return hits


def staged() -> list[str]:
    problems = []
    for path in git("diff", "--cached", "--name-only", "--diff-filter=AM").split():
        if BLOCKED_PATHS.match(path):
            problems.append(f"{path}: data/ · out/ · .env 는 커밋하지 않습니다")
            continue
        diff = git("diff", "--cached", "-U0", "--", path)
        added = [l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]
        problems += scan_lines(path, added)
    return problems


def all_files() -> list[str]:
    problems = []
    for path in git("ls-files").split():
        if BLOCKED_PATHS.match(path):
            problems.append(f"{path}: 추적되면 안 되는 경로")
            continue
        try:
            with open(path, encoding="utf-8") as f:
                problems += scan_lines(path, f.read().splitlines())
        except (UnicodeDecodeError, FileNotFoundError):
            pass
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--staged", action="store_true")
    g.add_argument("--all", action="store_true")
    args = ap.parse_args()

    problems = all_files() if args.all else staged()
    if problems:
        print("✋ 커밋을 막았습니다 (docs/04_security.md):", file=sys.stderr)
        for p in problems:
            print("  " + p, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
