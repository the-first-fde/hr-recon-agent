# 에이전트 작성 규칙 — 증거 규칙 · 프롬프트 · LLM 출력

에이전트의 행동은 세 곳에서 정해진다: **증거 규칙(YAML)**, **프롬프트**, **판정 코드**. 이 문서는 앞의 둘을 쓰는 법과 셋이 지킬 공통 규칙이다.

## 1. 공통 규칙

1. **근거 없는 상태 변경은 없다.** 모든 상태 제안에 `evidence_ref` 가 붙는다.
2. **규칙으로 되면 LLM을 쓰지 않는다.** 제목 일치 · 칸 채워짐 · 일정 종료로 판단할 수 있으면 YAML 규칙으로 쓴다.
3. **모르면 모른다고 한다.** 매칭이 둘 이상이거나 확신이 낮으면 증거를 붙이지 않고 「확인 필요」로 올린다.
4. **보내지 않는다.** 확인 문구는 초안까지만 쓴다.
5. **개인정보 허용 목록 밖을 읽지 않는다** (docs/04_security.md 2절).

## 2. 증거 규칙 (rules/evidence_rules.yaml)

### 형식

```yaml
- id: ON-38
  title: 4대보험 취득 신고 정보 전달
  owner: 인사            # 체크하는 담당
  with: [총무]           # 함께
  due: week1_fri         # docs/02_status_model.md 1절 표기
  condition: null        # career | laptop | null
  tier: auto             # auto | partial | manual
  hint: 보낸 메일(start) + 그 뒤 총무 회신(done, 메일 또는 챗 DM)
  evidence:
    - role: start        # start | done | blocker
      channel: gmail
      kind: sent
      to: 총무
      title_contains: ["[4대보험]", "{start_md} 입사자", "취득 신고"]
    - role: done
      after: start       # start 증거보다 뒤의 이벤트만
      any_of:
        - {channel: gmail, kind: received, from: 총무, title_contains: ["[4대보험]", "{start_md} 입사자"]}
        - {channel: chat, kind: dm, from: 총무, to: 인사, llm_signal: done}
  ask_if_missing: null   # manual 항목의 확인 문구 템플릿 ID
  rule_status: tested    # todo | draft | tested
```

### 조건 키

한 조건(dict) 안의 키는 모두 만족해야 한다(AND). 여러 조건은 `any_of`(하나라도) · `all_of`(모두, 가장 늦게 만족된 시각이 증거 시각)로 묶는다.

| 키 | 뜻 | 예 |
|---|---|---|
| `channel` · `kind` | 이벤트 채널 · 종류 (docs/05 1절) | `calendar` · `event_ended` |
| `title_contains` | 제목에 모두 들어 있음 | `["[계정 안내]"]` |
| `title_prefix` · `title_regex` · `title_not` | 제목 시작 · 정규식 · 들어 있으면 안 됨 | `"[1:1] {leader} · {name}"` |
| `text_contains` · `text_not` | 본문(메시지 · 칸 값)에 있음 · 없음 | `text_not: ["처리 전"]` |
| `from` · `to` | 보낸 사람 · 받는 곳. 역할(`인사` · `총무`)이나 자리 표시 | `from: "{name}"` |
| `target_contains` | 받는 곳(스페이스 이름 등)에 들어 있음 | `온보딩` |
| `count_at_least` | 맞는 이벤트가 n개 이상일 때, n번째 시각 | `8` (AI 교육) |
| `after: start` | 같은 항목 start 증거보다 뒤 | ON-35 · 38 |
| `llm_signal` | 규칙은 후보만 고르고, LLM이 done/blocker 로 판단해야 인정 (등급 B) | `done` |

자리 표시: `{name}` 입사자 · `{leader}` 리더 · `{buddy}` 버디 · `{start_md}` 입사일 M/D. 역할 이름은 YAML 맨 위 `roles` 와 케이스 정보로 바꾼다.

### 점검

```bash
python scripts/check_rules.py           # 56개 항목: 규칙이 찾은 완료일 vs 정답
python scripts/check_rules.py ON-38     # 한 항목의 근거 · LLM이 걸러야 할 후보
```

### 작성 체크리스트

- [ ] `id` · `title` · `owner` · `due` 가 양식 v3.2(데이터팩 온보딩 02)와 같다
- [ ] 제목 규칙은 데이터팩 06(메일) · 08(캘린더) 문구를 그대로 쓴다. 입사자 이름 자리는 `{name}`
- [ ] `done` 증거가 최소 하나다. 시작만 보이는 항목은 `tier: partial`
- [ ] LLM이 필요한 조건은 `llm_signal` 로만 표시한다 (규칙 안에 자연어 조건을 쓰지 않는다)
- [ ] `tests/test_rules.py` 에 리플레이 케이스(완료일 기대값)를 추가했다
- [ ] 통과하면 `rule_status: tested`

## 3. 프롬프트 (prompts/)

- 파일 하나가 프롬프트 한 버전이다. 고치면 `v2` 를 새로 만들고, 코드에서 버전을 고른다.
- 맨 위에 **목적 · 입력 · 출력 스키마 · 금지 · 예시** 순서로 쓴다.
- 예시는 데이터팩 가명과 가짜 값만 쓴다.
- 출력은 JSON 하나다. 설명 문장을 붙이게 하지 않는다.
- 입력에는 매핑 대상 문장 · 진행 중 케이스 이름 목록 · 후보 항목(ID와 제목)만 넣는다. 문장은 `redact()` 를 거친다.

## 4. LLM 출력 검증

```python
class MappingResult(BaseModel):
    case: str | None             # 케이스 이름. 모르면 null
    item_id: str | None          # "ON-38". 모르면 null
    signal: Literal["done", "blocker", "question", "unrelated"]
    confidence: float            # 0~1
    quote: str                   # 근거가 된 원문 일부, 60자 이하
    reason: str                  # 한 문장
```

- 스키마를 통과하지 못하면 1번 재시도하고, 그래도 실패하면 버린다.
- `item_id` 가 후보 목록에 없으면 버린다.
- `confidence < 0.7` 이면 증거로 쓰지 않고 다이제스트 「확인 필요」에만 올린다.
- 통과한 결과는 등급 B 증거가 된다(항상 승인 필요).

## 5. 확인 문구 초안

- 템플릿(`prompts/ask_templates.md`)을 먼저 쓰고, 다듬기가 필요할 때만 LLM을 쓴다.
- 문구에는 항목 이름 · 기한 · 무엇을 알려 주면 되는지 · 회신할 곳(메일 스레드나 스페이스, **개인 메시지 아님**)을 넣는다. 개인 메시지로 끝난 일은 남이 확인할 수 없기 때문이다(ON-38 교훈).
