---
name: add-evidence-rule
description: 온보딩 항목 ID(ON-01~56)를 받아 rules/evidence_rules.yaml 의 evidence 를 채우고 테스트를 추가한다. "ON-xx 규칙 써 줘", "증거 규칙 추가"에 쓴다.
---

# 증거 규칙 추가

## 입력

항목 ID 하나 이상 (예: `ON-10 ON-19 ON-22`).

## 순서

1. `conventions/agent_authoring.md` 2절(형식 · 체크리스트)을 읽는다.
2. `rules/evidence_rules.yaml` 에서 해당 항목의 `hint` · `tier` · `due` 를 읽는다.
3. 데이터팩 원문에서 정확한 문구를 찾는다 (읽기만, `data/raw` 는 수정 금지):
   - 메일 제목 → `data/raw/02_온보딩/06_입사_안내메일.md`
   - 캘린더 제목 → `data/raw/02_온보딩/08_첫주_캘린더_요청문구.md`
   - 노션 DB 속성 → `data/raw/02_온보딩/01_노션DB_구조.md`
   - 실제 일어난 날짜 → `data/raw/02_온보딩/05_*.md`
4. `evidence` 를 쓴다. 입사자 이름 자리는 `{name}`, 리더는 `{leader}`.
   - 규칙으로 되는 조건은 규칙으로. 자유 문장 해석이 필요할 때만 `llm_signal`.
   - 허용 목록(`docs/04_security.md` 2절) 밖 속성을 쓰지 않는다.
5. `rule_status: draft` 로 바꾼다.
6. `tests/test_rules.py` 가 통과하는지 `pytest tests/test_rules.py` 로 확인한다.
7. 리플레이 기대값(채다온 완료일)을 `data/ground_truth/chae_daon_2026-11-23.csv` 에서 찾아 PR 설명에 적는다.

## 하지 않는 것

- 판정 로직을 YAML에 넣지 않는다 (판정은 `src/recon/judge.py`).
- 데이터팩 원문 문장을 통째로 YAML에 복사하지 않는다 (제목 키워드만).
