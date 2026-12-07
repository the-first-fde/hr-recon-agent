# Git 작업 규칙

팀은 2명이다. 가볍게 가되, public 레포라서 데이터 유출만은 확실히 막는다.

## 1. 처음 한 번

```bash
git config core.hooksPath .githooks   # pre-commit: 개인정보 패턴 · data/ 파일 차단
```

## 2. 브랜치

- `main` 은 언제나 테스트가 통과하는 상태.
- 작업 브랜치: `{이니셜}/{이슈ID}-{짧은-설명}` (v1 은 백로그 ID)
  - 박정현 `jh/E2-01-auto-rules` · 이종은 `je/E3-01-deadlines`
- 이슈 ID 없는 작업은 GitHub Issue 를 먼저 만든다 (v2 작업 기준, `development_principles.md` 8절). v1 `backlog/BACKLOG.md` 는 더 늘리지 않는다.

## 3. 커밋

```
[E3-01] 기한 계산: 주말을 앞 평일로 당김

- D-3 이 토요일이면 금요일로
- 채다온 56개 기한 테스트 통과
```

- 첫 줄: `[이슈ID] 무엇을` (한국어 가능, 50자 안팎)
- 문서만 고치면 `[docs]`, 레포 설정은 `[chore]`
- Claude Code가 만든 커밋은 끝에 Co-Authored-By 줄을 남긴다.

## 4. PR

- 작은 PR. 이슈 하나 = PR 하나가 기본. PR 본문에 `Refs #N`.
- 리뷰어: 상대방 1명. v1 마감 전(12-02 ~ 12-03)에만 셀프 머지를 허용했다. v2 는 상대방 리뷰 뒤 사람이 머지한다.
- PR 설명 틀:

```markdown
## 무엇을
## 어떻게 확인했나 (테스트 · 리플레이 결과)
## 체크
- [ ] data/ · out/ 파일 없음
- [ ] 새 속성을 읽으면 docs/04_security.md 허용 목록을 고쳤음
- [ ] 문서와 코드가 같은 말을 함
```

## 5. 하지 않는 것

- `data/` · `out/` · `.env` 커밋 (훅이 막는다. `--no-verify` 쓰지 않는다)
- 데이터팩 원문 · 인터뷰 원문을 이슈 · PR 설명에 붙여 넣기
- `main` 에 강제 push
