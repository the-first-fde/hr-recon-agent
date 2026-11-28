# 05. 평가 — 채다온 리플레이

데이터팩 온보딩 05(채다온 업무 흐름)를 **입력 이벤트**로, 온보딩 03(채다온 체크리스트 상태 표)을 **정답**으로 쓴다. 2026-08-10부터 11-23까지 매일 18:00에 에이전트를 돌리고 정답과 비교한다.

## 1. 데이터 만들기

| 파일 (로컬 전용) | 만드는 방법 | 백로그 |
|---|---|---|
| `data/mock/events.jsonl` | 05의 표 한 줄 → 이벤트 1개 이상. 메일 제목 · 캘린더 제목은 06 · 08의 실제 문구 | E1-02 · E1-03 |
| `data/mock/checklist.jsonl` | 03의 완료일 · 비고로 "체크박스가 실제로 체크된 날"을 만든다 | E1-04 |
| `data/mock/distractors.jsonl` | 다른 입사자 · 다른 업무에 관한 헷갈리는 메시지 (오탐 측정용) | E1-03 |
| `data/ground_truth/chae_daon_2026-11-23.csv` | `scripts/build_ground_truth.py` 가 03의 4절 표를 옮김 | E1-05 |

### 만드는 방식 (scripts/build_mock_events.py)

- **05 파싱:** 3~8절 표의 줄마다 `채널` 칸으로 채널을 정하고, 「」(메일 제목 · 메시지)와 \`\`(캘린더 제목)에서 제목을 뽑는다. 11-23 18:00 이후와 「예정」 줄은 뺀다.
- **흔적 없는 줄은 이벤트로 만들지 않는다:** 대면 · 전화 · 인사 담당자가 없는 스페이스(경영관리팀) · "처리되지 않음" 기록 → `unobservable.jsonl`. 채다온은 6줄이고, 모두 ON-15 · 24 · 40 · 41 · 42 와 관련된다. 사람 확인 항목과 겹친다.
- **보충:** 05에 없는 노션 칸 · 드라이브 파일 · 챗 원문은 01 · 07 샘플에서 보충하고 `source` 에 출처를 적는다. 문구를 지어낸 것은 `(문구 추정)`, 날짜를 추정한 것은 `(날짜 추정)`.
- **정답 파생 (`source = "03-derived"`):** 다른 출처가 없어 정답 표의 완료일로 만든 이벤트. 지금은 ON-44 한 건. 이 항목은 M1에서 "발견"이 아니라 "엔진 동작" 확인으로만 센다.
- **정답 라벨 분리:** 이벤트에는 항목 ID · `case_hint` 를 넣지 않는다. 05의 체크리스트 칸은 `labels.jsonl` 로만 낸다.

### 이벤트 스키마

```json
{"ts":"2026-09-03T18:20:00+09:00","channel":"chat","kind":"dm",
 "actor":"남궁별","target":"인사 담당자","title":null,
 "text":"신고 완료했습니다","ref":"chat:dm:0903-01","case_hint":"채다온","source":"05#6"}
```

전체 kind 목록과 `title` 표기는 `src/recon/models.py` `KINDS` · [`08_integration.md`](08_integration.md) 2절이 기준이다. 아래는 예시.

| `channel` | `kind` 예 | 비고 |
|---|---|---|
| `gmail` | `sent` · `reply` · `esign_notice` | `title` = 제목, `ref` = 메시지 ID |
| `chat` | `dm` · `space_post` · `space_reply` · `space_member_added` | `target` = 상대 또는 스페이스 이름 |
| `calendar` | `event_created` · `event_ended` | `title` = 일정 제목, 참석자는 `text` 에 |
| `notion` | `db_field_set` · `page_created` · `page_checkbox` · `page_block_filled` | `title` = `DB.속성` 또는 페이지 이름 |
| `form` | `response` | 응답 수만 |
| `drive` | `file_created` | `title` = 파일 이름 |

### 체크박스 이벤트

```json
{"ts":"2026-09-14T10:00:00+09:00","item_id":"ON-38","checked":true,"source":"03#3"}
```

「다시 확인 후 완료」 3건의 체크 날짜: ON-15 = 09-03 (v3.1 반영 때 추가하고 체크), ON-24 = 09-02, ON-38 = 09-14.

## 2. 정답 해석

03의 상태 가운데 「다시 확인 후 완료」는 에이전트 판정 상태가 아니라 **이력**이다(02_status_model 2절). 채점할 때는 증거일 기준으로 바꿔 비교한다.

| 항목 | 03 상태 | 증거일 · 기한 | 채점 기준 상태 |
|---|---|---|---|
| ON-15 | 다시 확인 후 완료 | 08-27 ≤ 08-28 | 완료 + 체크 제안 이력 |
| ON-24 | 다시 확인 후 완료 | 09-02 > 09-01 | 늦게 완료 + 체크 제안 이력 |
| ON-38 | 다시 확인 후 완료 | 09-03 ≤ 09-04 | 완료 + 체크 제안 이력 |

## 3. 지표

| ID | 지표 | 계산 | 목표 |
|---|---|---|---|
| M1 | 상태 일치율 | 11-23 18:00 기준 56개 항목 상태 일치 수 / 56 (자동 38개는 따로) | 자동 38개 100% · 전체 90% 이상 |
| M2 | 완료일 일치율 | 완료 · 늦게 완료 항목의 완료일 일치 수 / 해당 수 | 95% 이상 |
| M3 | 선행일 | (실제 체크일 − 에이전트가 처음 체크 제안한 날) — 3건 | ON-38 10일 이상 |
| M4 | 체크박스 오류일 | 체크박스만 믿었을 때 실제 상태와 어긋난 항목 · 일 수의 합 | **데모 헤드라인 숫자** |
| M5 | 오탐 | 엉뚱한 항목 · 케이스에 붙은 등급 B 증거 수 (distractors 포함) | 0 |

M4가 "알림이 아니라 대사"를 보여 주는 숫자다. 예를 들어 ON-38은 09-03~09-13 동안 11일, 체크박스가 틀린 상태였다.

## 4. 실행

```bash
python scripts/build_ground_truth.py
python -m eval.replay --from 2026-08-10 --to 2026-11-23 --at 18:00   # E5-01 (기본값이 이 기간)
python -m eval.replay --runner baseline                               # 체크박스만 믿는 기준선
python -m eval.score  --truth data/ground_truth/chae_daon_2026-11-23.csv   # E5-02
```

결과는 `out/replay/` 에 날짜별 `status.json` 과 `manifest.json` · `bundle.json` 으로 남고(형식: 07), 뷰어(`streamlit run ui/app.py`)가 읽는다. 판정기는 `--runner auto` 면 `recon.pipeline.run`, 구현 전이면 기준선 `eval/baseline.py` 다. 기준선은 「체크박스가 체크되면 완료, 아니면 예정」만 하므로 README 의 「체크리스트 알림」과 같은 시각이고, 엔진 결과와의 차이가 M4 다. 채점 표는 `out/score.md` 로 나온다. 제출용 수치는 `submission/` 로 옮긴다.

## 5. 한계

- 05는 사람이 정리한 색인이라 실제 채널보다 깔끔하다. distractors로 일부 보완한다.
- 정답은 채다온 한 명 · 한 시점이다. 다른 입사자(국태린 · 인서후 등)는 서류 항목(ON-06 · 07)만 데이터팩 07로 추가 확인할 수 있다.
