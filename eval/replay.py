"""리플레이 실행기. 설계: docs/05_evaluation.md. 백로그: E5-01 (박정현).

python -m eval.replay --from 2026-08-10 --to 2026-11-23 --at 18:00
→ out/replay/{YYYY-MM-DD}/status.json · manifest.json · bundle.json (계약: docs/07_output_contract.md)

하루마다: 전날 status.json → recon.pipeline.run(prev=전날) → recon.output.write_json
"""
from __future__ import annotations


def main() -> None:
    raise SystemExit("E5-01 구현 전입니다. backlog/BACKLOG.md 참고")


if __name__ == "__main__":
    main()
