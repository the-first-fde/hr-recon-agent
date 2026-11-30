# hr-recon-agent

> 체크박스가 아니라 메일 · 챗 · 캘린더 · 노션 · 드라이브에 남은 **실제 흔적**으로 온보딩 진행을 확인하고, 둘이 어긋난 곳만 인사 담당자에게 올리는 **대사(reconciliation) 에이전트**.

포워드톤 HR AX 과제 팀 레포입니다. 처음 왔다면 이 파일 → [`docs/00_overview.md`](docs/00_overview.md) → [`BACKLOG`](backlog/BACKLOG.md) 순서로 읽으세요. 15분이면 팀과 같은 그림을 갖게 됩니다.

## 30초 그림

```mermaid
flowchart LR
  subgraph SRC["이미 남는 흔적 (7개 채널)"]
    M[지메일] --- C[구글 챗] --- K[캘린더]
    N1[노션 DB] --- N2[노션 페이지] --- F[구글 폼] --- D[드라이브]
  end
  R[(증거 규칙<br/>rules/evidence_rules.yaml)]
  SRC --> COL[수집] --> MAP["문장 → 항목 연결<br/>(LLM, 좁게)"] --> JUD["상태 판정<br/>(코드)"]
  R --> JUD
  JUD --> OUT1[온보딩 현황 표]
  JUD --> VIEW[로컬 뷰어<br/>status.json 읽기만]
  JUD --> OUT2[다이제스트 · 확인 문구 초안]
  OUT2 --> HR((인사 담당자<br/>승인))
  HR --> CL[원래 체크리스트 반영]
```

## 알림과 무엇이 다른가

알림은 **체크박스**를 보고, 이 에이전트는 **일이 실제로 됐는지**를 봅니다. 예: 4대보험 신고 정보 전달(ON-38).

| | 체크리스트 알림 | 대사 에이전트 |
|---|---|---|
| 기한일(09-04)에 하는 말 | "ON-38 기한 지남, 미체크" | "ON-38 완료로 보임. 근거: 09-02 보낸 메일 「[4대보험] 9/1 입사자…」, 09-03 총무 챗 「신고 완료했습니다」. 체크할까요?" |
| 인사 담당자가 할 일 | 메일함 · 챗을 직접 뒤짐 | 근거를 보고 승인 |
| 실제 확인 시점 | 09-14 | 09-03 저녁 |

## 하는 일 / 하지 않는 일

| 한다 | 하지 않는다 |
|---|---|
| 항목별 증거 수집 · 상태 제안 · 근거 링크 | 채용 · 수습 · 정규 전환 같은 **판단** |
| 체크박스와 실제 상태가 어긋난 곳 표시 | 메일 · 챗 **발송** (초안만 쓴다) |
| 증거 없는 항목에 보낼 확인 문구 **초안** | 개인정보 칸 **읽기** (도구 단계에서 차단) |
| 승인받은 항목을 원래 체크리스트에 반영 | 외부 웹 **배포** |

## 문서 지도

| 알고 싶은 것 | 문서 |
|---|---|
| 왜 · 무엇을 · 용어 | [`docs/00_overview.md`](docs/00_overview.md) |
| 구조와 코드/LLM 분담 | [`docs/01_architecture.md`](docs/01_architecture.md) |
| 상태 판정 규칙과 쓰기 권한 | [`docs/02_status_model.md`](docs/02_status_model.md) |
| 56개 항목을 어떤 채널로 확인하나 | [`docs/03_evidence_map.md`](docs/03_evidence_map.md) |
| 보안 가드레일 | [`docs/04_security.md`](docs/04_security.md) |
| 리플레이 평가와 지표 | [`docs/05_evaluation.md`](docs/05_evaluation.md) |
| 인사 담당자 인터뷰에서 얻은 것 | [`docs/06_interview_insights.md`](docs/06_interview_insights.md) |
| 백엔드 ↔ 프론트 출력 형식 (status.json) | [`docs/07_output_contract.md`](docs/07_output_contract.md) |
| 각자 만든 것을 붙이는 지점 · 첫 결합 | [`docs/08_integration.md`](docs/08_integration.md) |
| 이미 내린 결정과 이유 | [`docs/decisions/`](docs/decisions/) |
| 폴더 · 파일 규칙 | [`conventions/directory_rules.md`](conventions/directory_rules.md) |
| 증거 규칙 · 프롬프트 작성법 | [`conventions/agent_authoring.md`](conventions/agent_authoring.md) |
| 브랜치 · 커밋 · PR | [`conventions/git_workflow.md`](conventions/git_workflow.md) |
| 누가 무엇을 언제까지 | [`backlog/BACKLOG.md`](backlog/BACKLOG.md) |

## 빠른 시작

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
git config core.hooksPath .githooks         # 커밋 전 개인정보 · 데이터 파일 검사

# 데이터팩 원본을 data/raw/ 에 넣는다 (data/README.md 참고, 커밋되지 않음)
python scripts/build_ground_truth.py         # 정답 CSV → data/ground_truth/
python -m eval.replay --runner baseline      # 리플레이 (엔진이 붙으면 --runner 없이) → out/replay/<runner>/
python scripts/export_schemas.py             # 출력 계약을 바꿨을 때만: schemas/ 다시 만들기
pip install -e ".[ui]" && streamlit run ui/app.py   # 리플레이 뷰어 (ui/README.md)
```

## 데이터 주의 (public 레포)

이 레포는 public입니다. **데이터팩 원본과 거기서 만든 파일(`data/raw` · `data/mock` · `data/ground_truth`)은 커밋하지 않습니다.** 모두 `.gitignore` 와 pre-commit 훅으로 막혀 있고, 각자 로컬에서 스크립트로 다시 만듭니다. 문서에 나오는 사람 이름(채다온 · 남궁별 등)은 데이터팩의 가명입니다.

## 팀

| 이름 | 맡은 에픽 |
|---|---|
| 박정현 | 프론트: E7 리플레이 뷰어 · E1 데이터 · E2 증거 규칙 · E5 평가 |
| 이종은 | 백엔드: E3 판정 엔진 · E4 LLM 매핑 |
| 함께 | E0 레포 기반 · E6 제출물 |

제출 마감: **2026-12-03 (목) 23:59**
