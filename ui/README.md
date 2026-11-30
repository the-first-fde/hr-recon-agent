# ui/ — 로컬 리플레이 뷰어 (E7, 박정현)

원칙: 로컬에서만 열고 **읽기만** 한다 (ADR-005). 판정 · 집계 · 노션 쓰기 없음 (CLAUDE.md 9).

## 실행

```bash
pip install -e ".[ui]"                          # 처음 한 번 (streamlit · pandas)
streamlit run ui/app.py                         # 사이드바 「파일」에서 고른다
```

파일 목록은 코드가 `out/replay/<runner>/` · `docs/samples/` 에서 찾는다: 판정기별 `bundle.json`(엔진 → 기준선) → 날짜별 `status.json`(최근부터) → 샘플. 엔진 결과가 아니면 사이드바에 경고가 뜬다. 경로를 직접 입력받지 않는다 (경로 조작 방지, SonarQube S8707).

Windows: `.\.venv\Scripts\python -m streamlit run ui\app.py`

## 구조

| 파일 | 하는 일 |
|---|---|
| `app.py` | 화면 (Streamlit). 사이드바: 파일 · 날짜 · 입사자 · 걸러 보기 / 본문: 상태 요약 · 현황 표 · 제안 · 항목 상세 |
| `viewer_data.py` | 파일 읽기(계약 모델로 검증) · 걸러 보기 · 정렬 · 표시용 행. 화면 없이 테스트 (`tests/test_viewer_data.py`) |

- 입력 형식: `docs/07_output_contract.md`, 타입: `schemas/*.schema.json`
- 엔진이 없을 때는 샘플로 뜨고, 사이드바에 「샘플 데이터」 경고가 보인다
- 새 화면 로직은 `viewer_data.py` 에 먼저 넣고 테스트한다. `app.py` 에는 그리기만 둔다
