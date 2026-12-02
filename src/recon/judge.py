"""E3-04: 매치·체크박스로 상태, 불일치, 이력을 결정론적으로 조립한다."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta, timezone

from recon.evidence import RuleMatch
from recon.models import CheckState, Mismatch
from recon.output import DONE_STATUSES, Checkbox, EvidenceOut, HistoryOut, ItemStatus, Suggestion

KST = timezone(timedelta(hours=9))
_ACTIONS = {
    Mismatch.CHECK_SUGGESTED: "check",
    Mismatch.EVIDENCE_MISSING: "review",
    Mismatch.DATE_DIFF: "fix_date",
    Mismatch.BLOCKER: "ask",
}


def rule_evidence(match: RuleMatch) -> list[EvidenceOut]:
    """역할별 참조 중복을 제거하고 본문 없이 A 증거를 만든다."""
    evidence = {}
    for role, node in sorted(match.roles.items()):
        for event in sorted(node.events, key=lambda e: (e.ts, e.ref, e.model_dump_json())):
            if event.channel == "chat" and event.kind == "dm":
                continue
            key = role, event.ref
            if key not in evidence:
                evidence[key] = EvidenceOut(
                    grade="A", role=role, channel=event.channel, kind=event.kind,
                    ref=event.ref, ts=event.ts.astimezone(KST), title=event.title, quote=None,
                    actor=event.actor, confidence=None, source=event.source)
    return sorted(evidence.values(), key=lambda e: (e.ts, e.role, e.ref))


def checkbox_evidence(rule: dict, check: CheckState | None) -> EvidenceOut | None:
    """partial·manual 항목의 체크일을 H 완료 증거로 만든다."""
    if (rule["tier"] == "auto" or check is None or not check.checked
            or check.checked_on is None):
        return None
    return EvidenceOut(
        grade="H", role="done", channel="checklist", kind="checked",
        ref=f"checklist:{rule['id']}", ts=datetime.combine(check.checked_on, time(), KST),
        title=rule["title"], quote=None, actor=None, confidence=None, source=None)


def _completion(match: RuleMatch | None, evidence: list[EvidenceOut]) -> date | None:
    dates = [e.ts.astimezone(KST).date() for e in evidence if e.grade == "H"]
    if match and "done" in match.roles and any(
            e.grade == "A" and e.role == "done" for e in evidence):
        dates.append(match.roles["done"].ts.astimezone(KST).date())
    return min(dates) if dates else None


def _status(completed: date | None, due: date, today: date,
            evidence: list[EvidenceOut]) -> str:
    if completed is not None:
        return "늦게 완료" if completed > due else "완료"
    if today > due:
        return "지연"
    return "진행 중" if any(e.grade != "B" and e.role == "start" for e in evidence) else "예정"


def _mismatches(rule: dict, check: Checkbox, match: RuleMatch | None,
                evidence: list[EvidenceOut], status: str) -> list[str]:
    a_done = any(e.grade == "A" and e.role == "done" for e in evidence)
    found = set()
    if a_done and not check.checked:
        found.add(Mismatch.CHECK_SUGGESTED)
    if check.checked and not a_done and rule["tier"] == "auto":
        found.add(Mismatch.EVIDENCE_MISSING)
    if check.checked and a_done and check.checked_on is not None:
        completed = match.roles["done"].ts.astimezone(KST).date()
        if abs((check.checked_on - completed).days) > 2:
            found.add(Mismatch.DATE_DIFF)
    if status not in DONE_STATUSES and any(e.role == "blocker" for e in evidence):
        found.add(Mismatch.BLOCKER)
    return [m.value for m in Mismatch if m in found]


def _history(prev: ItemStatus | None, today: date, status: str,
             mismatch: list[str], checked: bool) -> list[HistoryOut]:
    history = [h.model_copy(deep=True) for h in prev.history] if prev else []
    row = HistoryOut(date=today, status=status, mismatch=mismatch, checked=checked)
    if history and history[-1].date == today:
        history[-1] = row
        if len(history) > 1 and (history[-2].status, history[-2].mismatch,
                                 history[-2].checked) == (status, mismatch, checked):
            history.pop()
    elif not history or (history[-1].status, history[-1].mismatch, history[-1].checked) != (
            status, mismatch, checked):
        history.append(row)
    return history


def _suggestions(rule: dict, mismatch: list[str], a_completed: date | None,
                 completed: date | None, evidence: list[EvidenceOut]) -> list[Suggestion]:
    suggestions = []
    title, owner = rule["title"], rule["owner"]
    for mismatch_kind in mismatch:
        if mismatch_kind == Mismatch.CHECK_SUGGESTED:
            ref = next(e.ref for e in evidence if e.grade == "A" and e.role == "done")
            text = f"{title} 완료로 보임 (근거 {ref}, {completed:%m-%d}). 체크할까요?"
        elif mismatch_kind == Mismatch.EVIDENCE_MISSING:
            text = f"{title} 체크됐지만 흔적을 못 찾음. 근거를 남겨 둘까요?"
        elif mismatch_kind == Mismatch.DATE_DIFF:
            text = f"{title} 완료일을 증거 기준 {a_completed:%m-%d}로 고칠까요?"
        else:
            ref = next(e.ref for e in evidence if e.role == "blocker")
            text = f"{title} 막힘 신호 (근거 {ref}). {owner} 담당에게 확인할까요?"
        suggestions.append(Suggestion(action=_ACTIONS[mismatch_kind], target=owner,
                                      text=text, template=None))
    return suggestions


def judge_item(rule: dict, *, applies: bool, due: date | None,
               match: RuleMatch | None, check: CheckState | None,
               as_of: datetime, prev: ItemStatus | None = None,
               mapped: Sequence[EvidenceOut] = ()) -> ItemStatus:
    """이미 계산된 적용 여부·기한과 매치를 출력 계약으로 변환한다."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    if applies and due is None:
        raise ValueError("applicable item requires due")
    today = as_of.astimezone(KST).date()
    if prev and prev.history and prev.history[-1].date > today:
        raise ValueError(f"{rule['id']}: history contains a future date")
    checkbox = Checkbox(checked=check.checked if check else False,
                        checked_on=check.checked_on if check else None)
    evidence = rule_evidence(match) if applies and match else []
    human = checkbox_evidence(rule, check) if applies else None
    if human:
        evidence.append(human)
    if applies:
        evidence.extend(e.model_copy(deep=True) for e in mapped if e.grade == "B")
    evidence.sort(key=lambda e: (e.ts, e.role, e.ref))
    completed = _completion(match, evidence) if applies else None
    status = _status(completed, due, today, evidence) if applies else "해당 없음"
    mismatch = _mismatches(rule, checkbox, match, evidence, status) if applies else []
    days_wrong = (prev.days_wrong if prev else 0) + int(
        applies and (status in DONE_STATUSES) != checkbox.checked)
    if prev and prev.history and prev.history[-1].date == today:
        days_wrong -= int(prev.applies and (prev.status in DONE_STATUSES) != prev.checkbox.checked)
    a_completed = (match.roles["done"].ts.astimezone(KST).date()
                   if match and "done" in match.roles else None)
    return ItemStatus(
        item_id=rule["id"], title=rule["title"], phase=rule["phase"], owner=rule["owner"],
        together=list(rule.get("with", [])), tier=rule["tier"], applies=applies,
        due=due if applies else None, status=status, completed_on=completed,
        checkbox=checkbox, mismatch=mismatch, days_wrong=days_wrong, evidence=evidence,
        history=_history(prev, today, status, mismatch, checkbox.checked),
        suggestions=_suggestions(rule, mismatch, a_completed, completed, evidence))
