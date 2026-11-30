# BACKLOG

제출 마감 **2026-12-03 (목) 23:59** 에서 거꾸로 짠 일정입니다. 담당 배분은 제안이고 바꿔도 됩니다. 상태는 체크박스로, 작업이 끝나면 PR 링크를 옆에 적습니다.

| 에픽 | 목표 | 담당 | 마감 |
|---|---|---|---|
| E0 | 레포 기반과 합의 | 함께 | 11-28 (토) |
| E1 | 리플레이 데이터 | 박정현 | 11-29 (일) |
| E2 | 증거 규칙 | 박정현 | 11-30 (월) |
| E3 | 판정 엔진 | 이종은 | 12-01 (화) |
| E4 | LLM 매핑 | 이종은 | 12-01 (화) |
| E5 | 평가 | 박정현 | 12-02 (수) |
| E6 | 제출물 | 함께 | 12-03 (목) |
| E7 | 리플레이 뷰어 (웹 화면) | 박정현 | 12-02 (수) |

역할: **박정현 = 프론트(E7) + 데이터 · 규칙 · 평가(E1 · E2 · E5)**, **이종은 = 백엔드(E3 · E4)**. 둘이 만나는 지점은 [`docs/08_integration.md`](../docs/08_integration.md).

## E0 레포 기반 (함께 · 11-28)

- [ ] **E0-01** 문서 세트를 읽고 이견 정리 — 완료 기준: README · docs 00~05 · conventions에 서로 이견 없음 (있으면 ADR로)
- [ ] **E0-02** 개발 환경 — `pip install -e ".[dev]"`, `pytest` 통과, `git config core.hooksPath .githooks`
- [ ] **E0-03** 데이터팩을 `data/raw/` 에 넣고 `scripts/build_ground_truth.py` 실행 — 56행 CSV 생성 확인
- [ ] **E0-04** 출력 계약 `docs/07_output_contract.md` 합의 — 이종은 리뷰 후 「확정」 (PR #2)
- [ ] **E0-05** 계약을 코드로: `src/recon/output.py` · `schemas/` · `tests/test_output_contract.py` · `models.KINDS` · ADR-005 · docs/08
- [ ] **E0-06** 걷는 뼈대 (11-29) — ON-01 한 항목으로 mock → `pipeline.run` → `status.json` → 뷰어까지 (docs/08 4절). ON-38 은 S4 이후 관측 불가

## E1 리플레이 데이터 (박정현 · 11-29)

- [x] **E1-01** 이벤트 스키마 확정 — docs/05_evaluation.md 1절을 `src/recon/models.py` `Event` 와 맞춤
- [x] **E1-02** 데이터팩 05 → `data/mock/events.jsonl` (메일 · 챗 · 캘린더) — 05의 표 모든 줄이 이벤트 1개 이상
- [x] **E1-03** 노션 · 폼 · 드라이브 이벤트 + distractors (다른 입사자 메시지 5개 이상)
- [x] **E1-04** 체크박스 이벤트 `data/mock/checklist.jsonl` — 03의 완료일 · 비고 기준. 「다시 확인」 3건은 실제 체크일
- [x] **E1-05** `build_ground_truth.py` 결과 검증 — 상태 수가 03의 2절 요약(완료 39 · 늦게 5 · 다시 확인 3 · 진행 중 2 · 지연 3 · 예정 4)과 같음

## E2 증거 규칙 (박정현 · 11-30)

- [x] **E2-01** 자동 38개 항목 `evidence` 작성 — `rule_status: draft` 이상
- [x] **E2-02** 일부 7개 항목 `evidence` (보이는 부분만) + `ask_if_missing`
- [x] **E2-03** 사람 확인 11개 확인 문구 템플릿 `prompts/ask_templates.md`
- [x] **E2-04** 규칙 스키마 검증 테스트 `tests/test_rules.py` — 56개 ID · due · owner가 양식과 같음
- [x] **E2-05** 규칙 점검 도구 `scripts/check_rules.py` + `tests/test_check_rules.py` — 자동 38개 완료일 = 정답, 다른 건 ON-15(관측 불가)뿐
- [ ] **E2-06** ON-11 tier 결정 — 05에 총무가 요청 DB에 노트북 준비를 기록한 줄(08-24)이 있음. partial 로 올리면 사람 확인 11 → 10

## E3 판정 엔진 (이종은 · 12-01)

- [ ] **E3-01** `deadlines.py` — 주말 · 공휴일 → 앞 평일. **채다온 56개 기한 = 03 기한** 테스트
- [ ] **E3-02** 조건 처리 (`career` · `laptop`) → 「해당 없음」
- [ ] **E3-03** 증거 매칭 — YAML 규칙 해석, 등급 A 증거 생성. 규칙에 쓰인 조건 키를 모두 지원한다 (agent_authoring 2절 · docs/08 3절)
- [ ] **E3-04** 상태 판정 + 이력 + 불일치 4종 (docs/02_status_model.md 2 · 3절)
- [ ] **E3-05** 출력 — `status.json` (`recon.output.StatusFile`, docs/07) + 사람용 현황 표 · 다이제스트(Markdown) → `out/`
- [ ] **E3-06** `pipeline.run` — ①~⑥을 엮는 하루 실행 진입점. 리플레이 · 운영이 같은 함수를 부른다 (`src/recon/pipeline.py`)
- [ ] **E3-07** KMS 지식 로더 `src/recon/knowledge.py` — Markdown + front matter 지식 파일(ID · 출처 · 버전 · 유효 기간 · 항목 ID) 검증 · 조회. 실제 지식 파일은 `data/knowledge/` (로컬 전용)

## E4 LLM 매핑 (이종은 · 12-01)

- [ ] **E4-01** `prompts/map_message.v1.md` 확정 + `MappingResult` 검증 · 재시도
- [ ] **E4-02** 매핑 대상 사전 필터 (채널 · 상대 · 기간 · 이름 포함) + `redact()`
- [ ] **E4-03** 핵심 3건 통과 — 총무 DM 「신고 완료」는 `should_map` 에서 걸러짐(S4, ON-38 자동 탐지 안 됨), 「팀 업무 페이지가 열리지 않음」→ ON-24 blocker, 「PC 보안 초대 메일을 받지 못했습니다」→ ON-31 blocker
- [ ] **E4-04** distractors 오탐 0건

## E5 평가 (박정현 · 12-02)

- [x] **E5-01** `eval/replay.py` — 08-10 ~ 11-23 매일 18:00 실행, 날짜별 `status.json` · `manifest.json` · `bundle.json`. `MockCollector` 구현. 판정기별 폴더 `out/replay/<runner>/`, 엔진이 기본이고 기준선(`eval/baseline.py`, 체크박스만 믿음)은 `--runner baseline` 으로 명시
- [ ] **E5-04** 엔진 · 매퍼로 리플레이 (이슈 #31) — `pipeline.run`(E3-06) · 매퍼(E4-01)가 붙으면 `python -m eval.replay` 로 전체 기간을 다시 돌리고 뷰어 · 채점 확인
- [ ] **E5-02** `eval/score.py` — 지표 M1~M5 (docs/05_evaluation.md 3절) → `out/score.md`
- [ ] **E5-03** 데모용 장면 3개 뽑기 — 현황 표가 채워지는 날, 09-03 ON-38 체크 제안, 최종 채점 표

## E7 리플레이 뷰어 (박정현 · 12-02)

원칙: 로컬에서만 열고 읽기만 한다 (ADR-005). 판정 · 집계는 하지 않는다.

- [ ] **E7-01** 기술 선택 (정적 HTML + `bundle.json` 또는 Streamlit) · `ui/` 뼈대 — 이유를 PR에 적는다 · 11-29
- [ ] **E7-02** 현황 표 — 56개 항목 · 상태 색 · 불일치 강조 · 담당 · 단계 필터. `docs/samples/status.sample.json` 으로 먼저 · 11-30
- [ ] **E7-03** 날짜 넘기기 — `bundle.json` 으로 08-10 ~ 11-23, 상태 요약 변화 · 12-01
- [ ] **E7-04** 항목 상세 — 근거(등급 · 채널 · 인용) · 타임라인(`history`) · `days_wrong` 배지 · 제안 문구 · 12-01
- [ ] **E7-05** 채점 화면 — `score.json` M1~M5, 데모 장면 3개(E5-03)로 바로 가는 링크 · 12-02

**줄이는 순서** (시간이 모자라면 아래부터 뺀다): E7-05 → E7-04의 타임라인 → E7-03. E7-02와 데모 장면 09-03 ON-38은 끝까지 지킨다. E2 · E5가 E7보다 먼저다 — 채점 숫자가 없으면 화면도 보여 줄 것이 없다.

## E6 제출물 (함께 · 12-03)

- [ ] **E6-01** 데모 영상 대본 `submission/video_script.md` (3~4분) — 12-02 저녁까지
- [ ] **E6-02** 데모 녹화 · 편집
- [ ] **E6-03** 팀 1페이지 요약 최종본 — 채점 수치 반영
- [ ] **E6-04** 팀원별 1페이지 `{팀명}_박정현` · `{팀명}_이종은` — 역할과 기여
- [ ] **E6-05** 팀 구글 드라이브 폴더 제출 — 결과물 · 1페이지 요약 · 팀원별 페이지, 23:00까지

## 다음 단계 (이번 범위 밖, 발표에서 한 줄)

- 실제 구글 · 노션 `McpCollector`
- 채용 확장: 지원자 서류 업로드 · 리더 검토 요청 대사
- 오프보딩: 계정 권한 회수 대사
- 양식 변경 영향 분석: 공지 → 항목 diff → 소급 적용 대상 목록
- 증거 규칙을 구글 시트로 옮겨 인사 담당자가 직접 편집
