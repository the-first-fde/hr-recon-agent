# 08. 결합 — 각자 만든 것이 한 번에 붙도록

프론트(박정현)와 백엔드(이종은)가 각자 개발한 결과가 같은 그림이 되도록 **두 사람이 만나는 지점(이음매)** 만 모았다. 각 이음매에는 기준 문서와 그것을 지키게 하는 테스트가 있다. 테스트가 없는 약속은 깨진다고 보고 테스트를 붙인다.

## 1. 누가 만들고 누가 읽나

| 이음매 | 만드는 사람 | 읽는 사람 | 기준 | 지키는 장치 |
|---|---|---|---|---|
| ① 리플레이 입력 `data/mock/*` | 박정현 (E1) | 엔진 (E3) | docs/05 1절 · `models.Event` | `tests/test_mock_data.py`, `Event` 의 kind 검사 |
| ② 증거 규칙 `rules/evidence_rules.yaml` | 박정현 (E2) | 엔진 (E3-03) | conventions/agent_authoring.md 2절 · 이 문서 3절 | `tests/test_rules.py` |
| ③ 하루 실행 진입점 `pipeline.run` | 이종은 (E3-06) | 리플레이 (E5-01) | `src/recon/pipeline.py` 시그니처 | 걷는 뼈대 (4절) |
| ④ 출력 `out/replay/<runner>/*/status.json` | 엔진 (E3-05 · E3-06) | 뷰어 (E7) · 채점 (E5-02) | docs/07 · `src/recon/output.py` | `tests/test_output_contract.py` · `schemas/` |
| ⑤ 채점 `out/score.json` | 박정현 (E5-02) | 뷰어 (E7) | docs/07 6절 · `output.ScoreFile` | 같음 |

데이터 파일(①의 결과)은 커밋하지 않는다. 대신 **같은 스크립트로 같은 파일을 만든다**: 두 사람 모두 `data/raw` 를 넣고 `python scripts/build_mock_events.py` 를 돌린다. `data/mock` 을 손으로 고치지 않는다.

## 2. 이벤트 표기 (①)

`kind` 는 `src/recon/models.py` 의 `KINDS` 안에서만 쓴다. 목록 밖 kind 는 `Event` 검증에서 떨어진다.

| `channel` | `kind` | `title` 표기 |
|---|---|---|
| `gmail` | `sent` · `received` · `reply` · `esign_notice` | 메일 제목 |
| `chat` | `dm` · `space_post` · `space_reply` · `space_member_added` | 없음 (`target` = 상대 또는 스페이스 이름, 본문은 `text`) |
| `calendar` | `event_created` · `event_ended` · `declined` | 일정 제목 (참석자는 `text` 의 「참석: …」) |
| `notion` | `db_field_set` · `db_row_created` · `page_created` · `page_checkbox` · `page_block_filled` · `page_edited` · `form_submission` | DB 칸은 `DB이름.속성`, 페이지 블록은 `페이지 이름.블록` |
| `form` | `response` · `status_note` | 폼 이름 (`status_note` 는 응답 한 건이 아닌 상황 기록) |
| `drive` | `file_created` · `sheet_row_added` | 파일 경로 (`입사 서류/{name}/…`) · 시트는 `시트이름.행` |

## 3. 증거 규칙 ↔ 이벤트 점검표 (②)

규칙의 조건은 ①에서 실제로 나오는 이벤트에만 맞을 수 있다. 조건 키와 뜻은 **conventions/agent_authoring.md 2절 「조건 키」 표가 기준**이고, 엔진(E3-03)은 그 표에 있는 키를 모두 지원한다. 규칙을 `tested` 로 올리기 전에 확인한다.

| 점검 | 확인 방법 |
|---|---|
| 규칙의 `kind` 가 2절 표에 있고, E1이 실제로 그 kind 를 낸다 | `python scripts/check_rules.py` — 규칙이 찾은 완료일 = 정답 |
| 스레드 · 순서 조건은 이벤트에 있는 값만 쓴다 | 스레드 ID는 없다. 순서는 `after: start` 로 쓴다 |
| 케이스 값은 자리 표시(`{name}` · `{leader}` · `{buddy}` · `{start_md}`)로만 가리킨다 | 개인 메일 등 허용 목록 밖 값은 쓰지 않는다 (04 2절) |
| 새 조건 키를 썼다 | agent_authoring 2절 표에 먼저 추가하고 이종은 리뷰 |

11-28 E2에서 고친 것: ON-38 받은 메일을 `reply` → `received` 로, `same_thread_as` 를 `after: start` 로, ON-05 개인 메일 참조를 `{name}` 으로.

규칙만 늘고 엔진이 모르는 키가 생기는 것이 가장 흔한 결합 실패다. 키 표를 바꾸는 PR의 리뷰어는 항상 엔진 담당이다.

## 4. 걷는 뼈대 — 첫 결합은 11-29

마지막 날 처음 붙이지 않는다. **한 항목**으로 파이프라인 끝에서 끝까지를 먼저 붙인다 (BACKLOG E0-06). 처음에는 ON-38 이었지만 S4 이후 완료 근거(총무 개인 메시지)를 볼 수 없어 **ON-01** (노션 입사자 DB 칸 · 등급 A · 08-12 완료)로 바꾼다.

1. 박정현: `build_mock_events.py` → `data/mock` (완료)
2. 이종은: `pipeline.run` 이 ON-01만 판정하고 나머지 55개는 「예정」으로 채운 `StatusFile` 을 낸다 (가짜 판정이어도 된다)
3. 박정현: `eval/replay.py` 가 08-10 ~ 11-23 동안 `run` 을 부르고 `status.json` · `bundle.json` 을 쓴다 (완료 · 기본 판정기가 엔진이라 `run` 이 구현되면 바로 엔진으로 돈다. 구현 전에는 `--runner baseline` 으로 기준선을 명시해서 돌린다)
4. 박정현: 뷰어가 샘플 대신 실제 `bundle.json` 을 읽어 08-12에 ON-01 「완료」를 보여 준다. 「체크 제안」 화면은 샘플(`docs/samples/`, 합성 메일 회신)로 확인한다

여기까지 되면 나머지는 각자 안쪽만 채우면 된다. 이음매는 이미 붙어 있다.

## 5. 계약을 바꾸는 법

1. 기준 문서(07 · 이 문서 · 05 1절)를 먼저 고친다
2. 모델(`output.py` · `models.py`)을 고치고 `python scripts/export_schemas.py`
3. 샘플(`docs/samples/`)을 맞추고 `pytest`
4. 키 이름을 바꾸거나 지웠으면 `schema_version` 을 올린다
5. PR 리뷰어는 **그 계약을 읽는 쪽**이다 (출력 계약이면 프론트, 이벤트 · 규칙이면 엔진)
