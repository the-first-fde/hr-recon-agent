"""PreToolUse 훅: data/raw (데이터팩 원본) 수정과 .env 쓰기를 막는다.

Claude Code가 Edit/Write 직전에 도구 입력 JSON을 stdin으로 넘긴다. exit 2 = 차단.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BLOCKED = [ROOT / "data" / "raw"]
BLOCKED_NAMES = {".env"}

data = json.load(sys.stdin)
target = (data.get("tool_input") or {}).get("file_path") or ""
if not target:
    sys.exit(0)

path = Path(target)
path = (path if path.is_absolute() else ROOT / path).resolve()

if path.name in BLOCKED_NAMES or any(path == b or b in path.parents for b in BLOCKED):
    print(f"{target}: data/raw 는 읽기 전용, .env 는 쓰지 않습니다 (CLAUDE.md 절대 규칙 1)", file=sys.stderr)
    sys.exit(2)
sys.exit(0)
