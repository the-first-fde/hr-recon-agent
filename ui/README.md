# ui/ — 로컬 리플레이 뷰어 (E7, 박정현)

- 원칙: 로컬에서만 열고 **읽기만** 한다 (ADR-005). 판정 · 집계 · 노션 쓰기 없음.
- 입력: `out/replay/bundle.json` (또는 날짜별 `status.json`), `out/score.json`. 형식은 `docs/07_output_contract.md`, 타입은 `schemas/*.schema.json`.
- 엔진이 없을 때: `docs/samples/status.sample.json` 으로 개발한다.
- 기술 선택은 E7-01 PR에서 정한다.
