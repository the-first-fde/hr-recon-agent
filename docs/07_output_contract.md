# 07. 출력 계약 — 백엔드 ↔ 프론트 (status.json)

- 상태: **확정** (2026-11-30, #3 리뷰에서 이종은 승인 · 8절 세 가지 합의 반영). 바꿀 때는 5절 3을 따른다.
- 예시 파일: [`docs/samples/status.sample.json`](samples/status.sample.json) — 채다온 09-03 18:00 기준, 항목 4개
- 코드: [`src/recon/output.py`](../src/recon/output.py) (Pydantic 모델) · [`schemas/`](../schemas/) (JSON Schema, 생성물) · 테스트 `tests/test_output_contract.py` — 샘플이 이 문서를 지키는지 매번 검사한다

## 1. 왜 지금 정하나

백엔드(E3 · E4 · E5)는 이 파일을 **쓰고**, 프론트(E7 리플레이 뷰어)는 이 파일을 **읽기만** 한다. 형식만 먼저 정해 두면 둘이 서로를 기다리지 않는다.

- 프론트는 엔진이 완성되기 전에 이 샘플로 화면을 만든다.
- 백엔드는 화면을 신경 쓰지 않고 이 형식대로만 내보낸다.

**원칙: 판정은 백엔드에서 끝낸다.** 프론트는 상태 · 불일치 · 제안 문구를 계산하지 않고 보여 주기만 한다. 걸러 보기 · 정렬 · 색칠만 프론트가 한다.

## 2. 파일 구조

```
out/                                ← 커밋하지 않음 (public 레포)
├─ replay/
│  ├─ pipeline/                     판정기별 폴더 (runner). 엔진 결과
│  │  ├─ manifest.json              실행 정보: 날짜 · 케이스 목록 · runner · mapper
│  │  ├─ 2026-08-10/status.json     그날 18:00 기준 상태
│  │  ├─ …
│  │  ├─ 2026-11-23/status.json
│  │  └─ bundle.json                manifest + 전 날짜 status 를 한 파일로
│  └─ baseline/                     체크박스만 믿는 기준선. 구조는 같다
└─ score.json                       채점 M1~M5 (E5-02)
```

- 날짜 폴더는 08-10 ~ 11-23, **106개**. 하루 = 파일 하나. 판정기마다 폴더가 달라 엔진 결과와 기준선이 서로 덮어쓰지 않는다.
- `bundle.json` 이 있는 이유: 브라우저에서 `file://` 로 연 HTML은 여러 파일을 `fetch` 하지 못한다. Streamlit이면 날짜별 파일을 읽어도 된다.

## 3. status.json

### 최상위

| 키 | 형식 | 설명 |
|---|---|---|
| `schema_version` | 문자열 | `"1.0"`. 키 이름을 바꾸거나 지우면 올린다 |
| `as_of` | 날짜시각 | 기준 시각. `2026-09-03T18:00:00+09:00` |
| `runner` | 문자열 | 누가 만들었나: `pipeline` 엔진 · `baseline` 체크박스만 믿는 기준선 · `sample` 손으로 만든 샘플. 뷰어 · 채점이 섞지 않게 |
| `rules_version` | 문자열 | 어떤 규칙 · 양식 판으로 판정했나 |
| `cases` | 배열 | 케이스(입사자)별 결과. 지금은 채다온 1명 |

### 케이스

| 키 | 형식 | 설명 |
|---|---|---|
| `case_id` | 문자열 | 케이스 키 (리플레이에서는 데이터팩 사번 `E-15`) |
| `name` | 문자열 | 입사자 이름 (가명) |
| `start_on` | 날짜 | 입사일 |
| `template_version` | 문자열 | 그날 적용된 양식 판. 채다온은 09-03부터 `v3.1`, 11-19부터 `v3.2` |
| `summary.status` | 객체 | 상태별 항목 수. 6개 키를 **항상** 다 넣는다 (0도) |
| `summary.mismatch` | 객체 | 불일치 종류별 항목 수. 4개 키를 항상 다 넣는다 |
| `items` | 배열 | 항목 상태. `item_id` 순서, 그날 양식에 있는 항목 전부 |

### 항목 (ItemState) — 핵심

| 키 | 형식 | 설명 | 프론트에서 |
|---|---|---|---|
| `item_id` | 문자열 | `ON-01` ~ `ON-56` | 행 키 |
| `title` | 문자열 | 항목 이름 (양식 그대로) | 표시 |
| `phase` | 문자열 | 양식의 시점 묶음 (아래 값) | 묶어 보기 |
| `owner` | 문자열 | 담당: 인사 · 총무 · 리더 · 버디 · 입사자 | 담당별 필터 |
| `together` | 문자열 배열 | 함께 (양식의 「(+…)」) | 표시 |
| `tier` | 문자열 | `auto` · `partial` · `manual` (증거 경로 등급) | 아이콘 |
| `applies` | 참/거짓 | 조건 항목이 이 케이스에 해당하나. 거짓이면 상태는 「해당 없음」 | 흐리게 |
| `due` | 날짜 · null | 기한 (주말 · 공휴일 → 앞 평일 반영 끝난 값). 해당 없음이면 null | 표시 |
| `status` | 문자열 | **증거로 본 실제 상태** (아래 6개 값) | 색 |
| `completed_on` | 날짜 · null | 완료일 = 가장 이른 done **매치**의 날짜. `all_of` 매치는 마지막 조건이 만족된 시각이므로, 검증은 「done 증거 가운데 하나의 날짜」로 한다 | 표시 |
| `checkbox` | 객체 | 원래 체크리스트의 체크박스 `{checked, checked_on}` | "체크박스 상태" 열 |
| `mismatch` | 문자열 배열 | 체크박스와 실제가 어긋난 종류 (아래 4개 값). 없으면 `[]` | **강조** |
| `days_wrong` | 정수 | 오늘까지 체크박스가 실제 상태와 달랐던 날 수 (누적, 연속일이 아님) | "누적 불일치 N일" 배지 · M4 |
| `evidence` | 배열 | 근거 목록 (아래). 시각 순 | 근거 펼치기 |
| `history` | 배열 | 상태 · 불일치 · 체크박스 중 하나라도 **바뀐 날만** `{date, status, mismatch, checked}`. 첫 줄은 케이스 시작일, 마지막 줄은 지금 값과 같다 | 타임라인 · 「다시 확인 후 완료」 구간 |
| `suggestions` | 배열 | 인사 담당자에게 올릴 제안 (아래). 우선순위 순, 없으면 `[]` | 다이제스트 패널 |

### 증거 (Evidence)

| 키 | 형식 | 설명 |
|---|---|---|
| `grade` | 문자열 | `A` 규칙 일치 · `B` LLM이 문장 해석 · `H` 사람이 체크박스로 확인 |
| `role` | 문자열 | `start` 시작 · `done` 끝남 · `blocker` 막힘 |
| `channel` | 문자열 | `gmail` · `chat` · `calendar` · `notion` · `form` · `drive` · `checklist` |
| `kind` | 문자열 | `sent` · `dm` · `space_post` · `event_ended` · `db_field_set` … (docs/05 1절) |
| `ref` | 문자열 | 원본을 가리키는 ID. 리플레이에서는 mock 이벤트의 `ref` |
| `ts` | 날짜시각 | 흔적이 생긴 시각 |
| `title` | 문자열 · null | 메일 제목 · 일정 제목 · `DB.속성` |
| `quote` | 문자열 · null | 근거 문장, **60자 이하, 개인정보 가림 처리 후** |
| `actor` | 문자열 · null | 누가 남겼나 (가명 · 역할명) |
| `confidence` | 숫자 · null | 등급 B만 0~1. 나머지 null |
| `source` | 문자열 · null | 데이터팩 위치 (`05#6`) — 리플레이 디버깅용 |

### 제안 (Suggestion)

| 키 | 형식 | 설명 |
|---|---|---|
| `action` | 문자열 | `check` 체크할까요 · `ask` 담당에게 물을까요 · `fix_date` 완료일 고칠까요 · `review` 근거 확인 |
| `target` | 문자열 · null | 물어볼 사람 (`ask` 일 때) |
| `text` | 문자열 | 다이제스트에 그대로 보여 줄 문장 |
| `template` | 문자열 · null | 확인 문구 템플릿 ID (`prompts/ask_templates.md`) |

## 4. 값 목록 (오타 나면 화면이 깨지므로 이 문자열 그대로)

| 키 | 값 |
|---|---|
| `status` | `완료` · `늦게 완료` · `진행 중` · `지연` · `예정` · `해당 없음` |
| `mismatch` | `체크 제안` · `근거 확인` · `날짜 차이` · `막힘 신호` |
| `phase` | `합격 확정 직후` · `입사 전 D-14` · `입사 전 D-7` · `입사 전 D-3 ~ D-1` · `첫날 오전 · 공통` · `첫날 오후 · 팀별` · `첫 주` · `30일` · `60일` · `90일 · 수습 종료` |
| `tier` | `auto` · `partial` · `manual` |

- 「다시 확인 후 완료」는 `status` 값이 **아니다.** `history` 에 `mismatch` 가 「체크 제안」인 구간이 있었던 항목이 그것이다 (docs/02 2절).
- 상태 · 불일치 값은 한국어 그대로 둔다. `src/recon/models.py` 의 `Status` · `Mismatch` 값과 같은 문자열이다.

## 5. 공통 규칙

1. 날짜는 `YYYY-MM-DD`, 날짜시각은 `+09:00` 붙인 ISO 8601.
2. **키를 빼지 않는다.** 값이 없으면 `null` 이나 `[]`. 프론트가 키 존재를 검사하지 않아도 되게.
3. 키 추가는 자유. 이름 변경 · 삭제는 `schema_version` 을 올리고 서로 알린다.
4. 백엔드는 Pydantic 모델로 만들고 `model_dump_json()` 으로 쓴다. 손으로 dict 를 만들지 않는다.
5. 개인정보: `quote` 는 `redact()` 거친 60자 이하. 개인 메일 · 연락처는 어떤 키에도 넣지 않는다.

## 6. manifest.json · bundle.json · score.json

```json
// manifest.json
{"schema_version": "1.0", "generated_at": "2026-12-01T17:40:00+09:00",
 "from": "2026-08-10", "to": "2026-11-23", "at": "18:00",
 "cases": [{"case_id": "E-15", "name": "채다온"}],
 "dates": ["2026-08-10", "2026-08-11", "…", "2026-11-23"],
 "runner": "pipeline", "mapper": "claude-sonnet-5-5 · prompts/mapping_v1",
 "rules_version": "evidence_rules v1"}

// bundle.json
{"manifest": { …위와 같음… }, "days": {"2026-08-10": { …status.json… }, "…": {}}}

// score.json (E5-02, 숫자는 자리 표시)
{"as_of": "2026-11-23T18:00:00+09:00",
 "m1": {"auto": {"match": 0, "total": 38}, "all": {"match": 0, "total": 56}},
 "m2": {"match": 0, "total": 0},
 "m3": {"ON-38": null, "ON-24": null, "ON-15": null},
 "m4": {"item_days": 0},
 "m5": {"false_positive": 0},
 "wrong": [{"item_id": "ON-xx", "truth": "완료", "judged": "지연", "reason": ""}]}
```

## 7. 이번 제안으로 바뀌는 것 (합의하면 반영)

> 출력 쪽은 `src/recon/output.py` 에 이미 반영했다(엔진 내부 `ItemState` 와 분리). 아래는 엔진 내부 모델 · 규칙 · 판정 문서에 남은 것이다.

- `models.py`: `ItemState` 를 위 표대로 고친다. `Evidence.grade` 에 `H` 추가, `Evidence.channel` 에 `checklist` 추가.
- `docs/02_status_model.md`: **사람 확인 항목(manual)은 체크박스 체크를 done 증거(등급 H)로 본다** 한 줄 추가. 이게 없으면 출입 등록(ON-41) 같은 항목은 영원히 「지연」이 된다.
- `rules/evidence_rules.yaml`: 항목마다 `phase` 추가 (E2).

## 8. 합의한 것 (2026-11-30, #3 리뷰)

- [x] 날짜별 파일 + `bundle.json` 둘 다 낸다 (Streamlit 은 둘 다 읽는다)
- [x] `history` 에 불일치 · 체크박스 변화도 넣는다 → `{date, status, mismatch, checked}`
- [x] 제안은 배열 `suggestions` 로 둔다 (여러 제안을 받아 두고, 화면은 우선순위대로 보여 준다)
- [x] `runner` (status · manifest) 와 `mapper` (manifest) 를 넣어 엔진 · 기준선 결과를 섞지 않는다
- [x] `completed_on` 검증은 「done 증거 가운데 하나의 날짜」 (`all_of` 시각 규칙과 충돌하지 않게)
