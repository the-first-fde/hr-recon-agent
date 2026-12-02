# data/ — 로컬 전용

이 폴더의 파일은 **커밋되지 않습니다** (public 레포 · `.gitignore` · pre-commit 훅). 각자 데이터팩을 받아 아래처럼 넣고 스크립트로 나머지를 만듭니다.

## raw/ — 데이터팩 원본 (읽기 전용)

데이터팩 폴더 구조를 그대로 둡니다.

```
data/raw/
├─ 00_공통/
│  ├─ 01_기준표.md
│  ├─ 02_조직도.md
│  ├─ 03_*.md                     노션 인사 구조 지도
│  └─ 05_AI_사용_보안_가이드.md
└─ 02_온보딩/
   ├─ 01_노션DB_구조.md
   ├─ 02_온보딩_체크리스트_양식.md
   ├─ 03_온보딩_체크리스트_예시_채다온.md   ← 정답 원본
   ├─ 04_온보딩_체크리스트_변경기록.md
   ├─ 05_*.md                     채다온 업무 처리 흐름 ← 리플레이 입력 원본
   ├─ 06_입사_안내메일.md
   ├─ 07_입사서류_목록_폴더구조.md
   └─ 08_첫주_캘린더_요청문구.md
```

## mock_normal/ — 정상 온보딩 비교 케이스 (E1-06)

```bash
python scripts/build_normal_case.py                                  # 원본 필요 없음 (규칙에서 합성)
python -m eval.replay --mock data/mock_normal --out out/replay/normal
```

합성 가명 하윤슬(콘텐츠팀 · 경력 · 노트북 · 10-05 입사, 양식 v3.1 → 11-19 v3.2). 막힘 없이 모든 항목이 기한 날 끝나고 담당자가 그날 체크한다. 흔적은 `rules/evidence_rules.yaml` 증거 조건에서 바로 만들고 엔진 증거 매칭으로 기한 안 완료를 확인한 뒤 쓴다 — 엔진 성능 측정이 아니라 채다온과 나란히 볼 기준선이다. 파일 형식은 `mock/` 과 같고 `distractors.jsonl` 은 빈 파일이다. `--mock` 을 바꾸면 `--out` 이 필수다(채다온 측정 폴더를 덮지 않음).

## mock/ — 리플레이 입력 (E1)

```bash
python scripts/build_mock_events.py     # 03 · 05 원본 필요
```

| 파일 | 내용 | 엔진 입력? |
|---|---|---|
| `cases.json` | 케이스 (03 1절에서 파싱) | 예 |
| `events.jsonl` | 05 파싱 + 보충 이벤트. 정답 라벨 없음 | 예 |
| `distractors.jsonl` | 헷갈리는 가짜 이벤트 (M5 오탐 측정) | 예 (events 와 섞어서) |
| `checklist.jsonl` | 원래 체크박스가 체크된 날 | 예 |
| `labels.jsonl` | 이벤트 ref → 관련 항목 ID | **아니요.** 평가 · 디버깅 전용 |
| `unobservable.jsonl` | 흔적이 남지 않는 05 줄과 이유 · 개인 메시지(S4) | 아니요. 한계 보고용 |
| `blocked_dm.jsonl` | 챗 개인 메시지. 수집 · 매핑 차단 검증용 fixture (docs/04 S4) | **아니요.** 수집기가 읽지 않는다 |
| `decisions.jsonl` | 「반영하지 않음」 결정 (docs/07 9절 `Decision`). 손으로 쓴다, 없으면 결정 없음 | 예 (E8-06 반영 확인) |

스키마는 `docs/05_evaluation.md` 1절.

## knowledge/ — 시점별 지식 (E8-10)

```bash
python scripts/build_knowledge.py       # 02 양식 CSV · 04 변경기록 · 00/05 가이드 필요
```

| 파일 | 문서 ID · 판 | 원본 |
|---|---|---|
| `onboarding-checklist_v3.md` · `_v3.1.md` · `_v3.2.md` | `onboarding-checklist` v3 · v3.1 · v3.2 | 02 양식(v3.2) + 04 2절로 이전 판 복원 |
| `ai-security-guide_2026-11-18.md` | `ai-security-guide` 2026-11-18 | 00/05 1부 (11-18 공지 요지) |
| `ga-procedure_2026-08-27.md` | `ga-procedure` 2026-08-27 | 04 3절 「무엇이 바뀌었나」 |

문서 ID · 판 · 적용일은 `docs/08_integration.md` 6절. 형식은 E3-07 로더(`src/recon/knowledge.py`). 정책 · 절차 문서에는 영향 항목(`item_ids`)을 적지 않는다.

v3 · v3.1 본문은 04 변경기록의 「변경 전」 요약으로 복원한 것이라 원래 행 전체가 아니다. 04 는 E8-08 채점 기준과 같은 출처이므로 반영 확인 채점은 순환 평가가 된다.

## ground_truth/ — 정답 (E1-05)

```bash
python scripts/build_ground_truth.py    # → ground_truth/chae_daon_2026-11-23.csv
```
