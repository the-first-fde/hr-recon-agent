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

## mock/ — 리플레이 입력 (E1)

`events.jsonl` · `checklist.jsonl` · `distractors.jsonl`. 스키마는 `docs/05_evaluation.md` 1절.

## ground_truth/ — 정답 (E1-05)

```bash
python scripts/build_ground_truth.py    # → ground_truth/chae_daon_2026-11-23.csv
```
