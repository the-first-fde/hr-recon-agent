"""체크박스만 믿는 기준선 — pipeline.run 이 나오기 전 리플레이 · 뷰어용 대역. 백로그: E5-01 (박정현).

recon.pipeline.run 과 같은 모양으로 부를 수 있다 (eval/replay.py 가 바꿔 끼운다).

판정 규칙은 하나뿐이다: **원래 체크박스가 체크됐으면 「완료」, 아니면 「예정」.**
README 의 「체크리스트 알림」 열과 같은 시각이라, 엔진이 나오면 둘의 차이가 곧 대사 에이전트의 가치다 (M4).

일부러 하지 않는 것 (엔진 E3 의 몫이라 여기서 흉내 내지 않는다):
- 기한 계산(due = null) · 조건 항목(applies = true) · 늦게 완료 · 지연 · 진행 중
- 증거 수집 · 불일치(mismatch = []) · days_wrong(0) · 제안(suggestions = [])
- 양식 판별 활성 항목: 지금은 모든 날 56개 전부. 판별 항목 목록은 E3-08(시점별 업무 규칙, 이종은)의
  공통 함수가 생기면 pipeline 과 함께 쓴다 (#6 리뷰)
"""
from __future__ import annotations

from datetime import datetime, time

from recon.clock import KST, kst_date
from recon.collectors import Collector, template_version_on
from recon.output import (SCHEMA_VERSION, CaseStatus, Checkbox, EvidenceOut, HistoryOut, ItemStatus,
                          StatusFile)

LABEL = "기준선 (체크박스만 믿음)"


def rules_version(rules: dict) -> str:
    return f"evidence_rules v{rules['version']} · template {rules['template']}"


def _item(rule: dict, check, prev: ItemStatus | None, day) -> ItemStatus:
    checked = bool(check and check.checked)
    status = "완료" if checked else "예정"
    evidence = []
    if checked:
        evidence.append(EvidenceOut(
            grade="H", role="done", channel="checklist", kind="checked", ref=f"checklist:{rule['id']}",
            ts=datetime.combine(check.checked_on, time(0, 0), tzinfo=KST), title=None, quote=None,
            actor=None, confidence=None, source="data/mock/checklist.jsonl"))
    history = list(prev.history) if prev else []
    if not history or (history[-1].status, history[-1].mismatch, history[-1].checked) != (status, [], checked):
        history.append(HistoryOut(date=kst_date(day), status=status, mismatch=[], checked=checked))
    return ItemStatus(
        item_id=rule["id"], title=rule["title"], phase=rule["phase"], owner=rule["owner"],
        together=rule.get("with") or [], tier=rule["tier"], applies=True, due=None, status=status,
        completed_on=check.checked_on if checked else None,
        checkbox=Checkbox(checked=checked, checked_on=check.checked_on if checked else None),
        mismatch=[], days_wrong=0, evidence=evidence, history=history, suggestions=[])


def run(collector: Collector, rules: dict, as_of: datetime, *, prev: StatusFile | None = None,
        mapper=None) -> StatusFile:  # noqa: ARG001 — pipeline.run 과 같은 시그니처를 맞추려고 받는다
    prev_items = {(c.case_id, i.item_id): i for c in (prev.cases if prev else []) for i in c.items}
    cases = []
    for case in collector.cases(as_of):
        checks = collector.checklist_state(case, as_of)
        items = [_item(r, checks.get(r["id"]), prev_items.get((case.case_id, r["id"])), as_of)
                 for r in rules["items"]]
        cases.append(CaseStatus(case_id=case.case_id, name=case.name, start_on=case.start_on,
                                template_version=template_version_on(case, kst_date(as_of)),
                                summary=CaseStatus.summarize(items), items=items))
    return StatusFile(schema_version=SCHEMA_VERSION, as_of=as_of, runner="baseline",
                      rules_version=rules_version(rules), cases=cases)
