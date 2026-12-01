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
| ⑥ 최신화 `out/replay/<runner>/*/freshness.json` | 엔진 (E8-03 · E8-05 · E8-06) | 뷰어 최신화 탭 (E8-07) · 채점 (E8-08) | docs/07 9절 · `output.FreshnessFile` · 이 문서 6절 | `tests/test_freshness_contract.py` · `schemas/` |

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

## 6. 최신화 입력 계약 (E8 · 제안, 12-01 첫 통합 전에 확정)

세 사람이 따로 만들어도 같은 v3.2 장면이 나오도록, 가짜 노션 환경 · 지식 데이터 · 엔진이 같은 이름과 값을 쓴다. 실제 노션 연동은 이번 범위 밖이다(ADR-006 · 다음 단계).

| 무엇 | 엔진 · 리플레이 (이종은) | 지식 데이터 (이종은, E8-10) | 가짜 노션 화면 (윤예빈) |
|---|---|---|---|
| 문서 식별 | `doc_id` = KnowledgeDoc `id`. 항목 단위는 `item_id`(ON-xx) | `data/knowledge/*.md` front matter `id` | 페이지 속성 「문서 ID」에 같은 값 |
| 판 · 적용일 | KnowledgeDoc `version` · `effective_from` · `effective_to` | 데이터팩 04 변경기록의 날짜 (v3 · v3.1 2026-09-03 · v3.2 2026-11-19) | 페이지 속성 「판」 · 「적용일」 |
| 변경 신호 | 기존 Event (2절). 공지 메일 = `gmail/received`, 스페이스 공지 = `chat/space_post`. 새 kind 를 만들지 않는다 | `data/mock/events.jsonl` (11-18 전사 보안 수칙 메일) | 메일 화면 |
| 원본 재조회 | `as_of` 에 유효한 판(`effective_from ≤ as_of < effective_to`)을 읽기만 한다. 리플레이는 날짜별 스냅샷 | 판마다 파일 하나 | 화면만 (엔진이 읽지 않음) |
| 반영 확인 입력 | 다음 실행의 판 + `rules/evidence_rules.yaml` + 입사자 체크리스트 상태 | — | 수정 전 · 후 화면 |
| 실제 노션 연동 | 없음. `McpCollector` 는 다음 단계, 읽기 전용 | — | 화면 연출 |

시연 v3.2 의 기준값 (세 곳이 같아야 한다): 신호 2026-11-18 전사 보안 수칙 메일 · 반영 판 v3.2 (2026-11-19) · 고칠 곳 7 · 소급 대상 채다온 (11-18 기한 미정 → 11-19 체크리스트에 생기고 기한 2026-11-25). 고칠 곳은 보충 자료 13 「정보가 바뀔 때 함께 고치는 문서」 2-2 표를 따른다:

| 13 2-2 의 문서 | 고칠 곳 (고칠 사람) | 파파라치에서 | 11-19 · 11-23 결과 |
|---|---|---|---|
| 온보딩 준비 체크리스트 양식 | ON-30 · ON-32 추가, ON-24 · ON-46 · ON-47 수정 (인사 담당자) | `onboarding-checklist` 제안 5. 새 항목 번호는 11-19 반영 확인에서 찾는다 | 반영됨 5 |
| 진행 중인 입사자의 체크리스트 | 같은 항목, 채다온 소급 (인사 담당자) | 제안의 `retro` (소급 대상) | 반영됨, 기한 11-25 |
| 온보딩 페이지 양식 (다음 입사자용) | 「전사 보안 수칙 공지 읽고 회신」 체크박스 (인사 담당자) | `onboarding-page-template` 제안 1 | **확인 필요**: 양식 원본과 수정 기록이 없어 대조 불가 |
| 노션 규정 페이지 「신규 입사자 보안 교육」 | 공지 내용 (경영관리팀) | `security-training-page` 제안 1 | **남음**: 11-23 기준 아직 옮기지 않음 (13 2-2 · 04 4절) |
| 이미 입사한 사람의 온보딩 페이지 | 고치지 않는다. 채다온에게는 11-19 챗으로 회신 요청 | **제안하지 않는다** (13 2-2 · 14 3절). 회신은 ON-32 증거로 status.json 이 본다 | — |
| 공통 오리엔테이션 캘린더 일정 | 보안 수칙 · AI 사용 기준 안내 (인사 담당자) | 문서가 아니라 ON-30 의 실행. ON-30 증거(캘린더)로 status.json 이 본다 | — |
| 인사 담당자 메모 「AI 사용과 보안 가이드」 | 공지 요지와 인사 업무 기준 (인사 담당자) | 고칠 곳이 아니라 근거 지식 `ai-security-guide` 자체 | — |

보충 자료에서 함께 정한 것:

- **고칠 사람(`target.owner`)은 07 「업무별 권한과 알림」의 역할 이름**을 쓴다: 양식 · 온보딩 페이지는 인사 담당자, 노션 규정 페이지는 경영관리팀. 양식 변경을 승인하는 사람은 정해지지 않았다(07 3절 #13) — 화면은 「고칠 사람」만 보여 준다.
- **판 번호는 양식 머리말을 읽는다** (14 1절: 인사 담당자가 손으로 적음). 노션 「업데이트」 칸은 쓰지 않는다 — 입사자 체크리스트는 체크할 때마다 바뀌어 양식이 바뀐 날과 구별되지 않는다 (14 2절).
- **다음 사례 (시연 밖, 확인 필요로 다룰 것)**: 규정 페이지끼리 다른 값 — 「신규 입사자 보안 교육」 2절 화면 잠금 5분 ↔ 5절 10분, 복리후생 자기개발비 「연 1회」 ↔ 2025 공지 「상 · 하반기」 (08 개정이력 6절). 어느 쪽이 맞는지 정해지지 않았으면 코드가 고르지 않고 확인 필요 + 이유.
- 보충 자료 09 「채다온님 온보딩 페이지」는 두 판이 왔다. 11-19 줄이 추가된 판은 13 · 14 와 어긋나므로, 「입사 뒤 고치지 않음」(첫 판) 을 기준으로 한다 — 담당자 확인 대상.

11-18 에 엔진은 v3.2 를 모른다. 새 항목 번호(ON-30 · ON-32)는 제안에 쓰지 않고, 11-19 반영 확인에서 원본을 읽어 찾는다 (07 9절 「사후 정보 금지」).

**문서 ID · 판 표기 — 공통 기준** (2026-11-30 이종은 합의, #41). 지식 데이터(`id` · `version` · `effective_from`), 엔진 출력(`doc_id`), 가짜 노션 페이지 속성(「문서 ID」 · 「판」 · 「적용일」)이 모두 이 값을 그대로 쓴다:

| `doc_id` | 무엇 | 판 (`version` · `effective_from`) |
|---|---|---|
| `onboarding-checklist` | 02 온보딩 체크리스트 양식 (template) | `v3` 2026-07-01 · `v3.1` 2026-09-03 · `v3.2` 2026-11-19. v3 의 07-01 은 04 변경기록의 월 단위 기록 「2026-07」을 날짜로 보정한 값이다 |
| `ai-security-guide` | 00/05 AI 사용과 보안 가이드 · 전사 보안 수칙 공지 (policy) | `2026-11-18` 2026-11-18 |
| `ga-procedure` | 총무 절차 변경 공지 (procedure, v3.1 사례) | `2026-08-27` 2026-08-27 |
| `onboarding-page-template` | 온보딩 페이지 양식 (다음 입사자용, 13 2-2) | 판 없음 (원본 · 수정 기록이 데이터팩에 없음) |
| `security-training-page` | 노션 규정 페이지 「신규 입사자 보안 교육」 (전사 위키, 경영관리팀 관리 · 13 2-2 · 08 개정이력) | 판 없음. 11-23 기준 2026-11-18 공지 미반영 |

유효 기간은 KMS 계약과 같이 **시작일 포함 · 종료일 제외** — `effective_from ≤ 날짜 < effective_to` (예: v3.1 은 2026-09-03 부터 2026-11-18 까지, 11-19 부터 v3.2).

정책 · 절차 문서에 영향 항목(`item_ids`)을 미리 적지 않는다. 적으면 E8-03 이 찾아야 할 답(고칠 곳)을 지식 데이터에 넣는 셈이다.

엔진 출력 형식은 07 9절 `freshness.json`. 변경 제안 ID 는 `make_proposal_id()` 로 만든 `{target doc_id}@{source doc_id}@{source version}/{item_id · new-N · part-N}/{op}` (예: `onboarding-checklist@ai-security-guide@2026-11-18/ON-24/modify` · `…/new-1/add`).
