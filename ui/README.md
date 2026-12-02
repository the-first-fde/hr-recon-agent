# ui/ — 로컬 리플레이 뷰어 (E7 · E8-07, 박정현)

원칙: 로컬에서만 열고 **읽기만** 한다 (ADR-005). 판정 · 집계 · 노션 쓰기 없음 (CLAUDE.md 9).

## 실행

```bash
pip install -e ".[ui]"                          # 처음 한 번 (streamlit · pandas)
streamlit run ui/app.py                         # 왼쪽 메뉴: 자료 최신화(기본) · 온보딩 상태
```

**자료 최신화** (E8-07): `out/replay/<runner>/` 가운데 `*/freshness.json` 이 있는 판정기 폴더(엔진 → 기준선) → 샘플 폴더 `docs/samples/freshness/` 순으로 고른다. 날짜는 7일 이하(샘플 · 시연)면 본문 위 버튼(「11-18 (수)」)으로, 그보다 많으면(엔진 전체 기간) 사이드바 막대로 고른다. 11-18(체크리스트 초안 5곳 남음) → 11-19(체크리스트 반영됨, 새 항목 ON-30 · ON-32 찾음) → 11-23(같은 상태)을 넘겨 본다. 체크리스트 밖 두 곳(노션 규정 페이지 · 온보딩 페이지 양식)은 원본을 읽지 못해 사흘 내내 「확인 필요」다. 맨 위에 흐름 네 단계와 그날 한 줄 요약(바뀐 규칙 · 고칠 곳 · 반영됨, 파일 값 그대로)을 두고, 「남은 일」(남음 · 확인 필요 · 소급 확인)과 「끝난 일」을 한 줄에 나란히 놓아 첫 화면에 목록까지 보이게 한다(영상 녹화용). 초안 상세의 「초안 복사」는 담당자가 원본에 붙여 넣을 문구다. 소급 대상에는 같은 폴더 · 같은 날 `status.json` 의 항목 상태를 붙인다(있을 때만, 값 그대로). `as_of` · `runner` 가 그날 `freshness.json` 과 다르거나 파일이 깨졌으면 잇지 않고 경고만 띄운다(「진행」 칸만 빈다). 한 폴더 안 날짜별 `runner` 가 섞여 있으면 열지 않는다. 형식은 docs/07 9절.

**온보딩 상태** (E7): 파일 목록은 코드가 `out/replay/<runner>/` · `docs/samples/` 에서 찾는다: 판정기별 `bundle.json`(엔진 → 기준선) → 날짜별 `status.json`(최근부터) → 샘플. 엔진 결과가 아니면 사이드바에 경고가 뜬다. 경로를 직접 입력받지 않는다 (경로 조작 방지, SonarQube S8707).

Windows: `.\.venv\Scripts\python -m streamlit run ui\app.py`

## 구조

| 파일 | 하는 일 |
|---|---|
| `app.py` | 진입점. 페이지 둘을 메뉴로 묶는다 (`st.navigation`) |
| `freshness_page.py` | 자료 최신화 화면. 사이드바: 결과 · 날짜 · 걸러 보기 / 본문: 변경 신호 · 반영 확인 요약 · 고칠 곳 · 초안 상세(지금 / 바꿀 내용 / 근거 / 반영 확인) · 소급 대상 |
| `freshness_data.py` | freshness.json 읽기(계약 모델로 검증) · 걸러 보기 · 정렬 · 표시용 행. `tests/test_freshness_view.py` |
| `status_page.py` | 온보딩 상태 화면. 사이드바: 파일 · 날짜 · 입사자 · 걸러 보기 / 본문: 상태 요약 · 현황 표 · 제안 · 항목 상세 |
| `viewer_data.py` | status.json · bundle.json 읽기(계약 모델로 검증) · 걸러 보기 · 정렬 · 표시용 행. `tests/test_viewer_data.py` |

- 입력 형식: `docs/07_output_contract.md`, 타입: `schemas/*.schema.json`
- 엔진이 없을 때는 샘플로 뜨고, 사이드바에 「샘플 데이터」 경고가 보인다
- 새 화면 로직은 `viewer_data.py` 에 먼저 넣고 테스트한다. `app.py` 에는 그리기만 둔다
