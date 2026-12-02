"""E3-04: 합성 입력으로 상태·불일치·이력 계약을 검증한다."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

import pytest

from recon.evidence import LlmCandidate, MatchContext, NodeMatch, RuleMatch, evaluate_node
from recon.judge import checkbox_evidence, judge_item, rule_evidence
from recon.models import CheckState, Event
from recon.output import ItemStatus

KST = timezone(timedelta(hours=9))
DUE = date(2026, 9, 3)


def stamp(day=3, hour=12):
    return datetime(2026, 9, day, hour, tzinfo=KST)


def event(day=3, ref="mail:1", **fields):
    return Event(ts=stamp(day), channel="gmail", kind="received", ref=ref,
                 title="합성 알림", actor="총무", source="synthetic", text="비공개 합성 본문", **fields)


def matched(role="done", day=3):
    e = event(day)
    return RuleMatch("ON-01", {role: NodeMatch(e.ts, (e,))}, ())


@pytest.fixture
def rule():
    return dict(id="ON-01", title="합성 업무", phase="첫 주", owner="인사", tier="auto")


def run(rule, **kwargs):
    return judge_item(rule, **(dict(applies=True, due=DUE, match=None, check=None,
                                   as_of=stamp()) | kwargs))


def checked(day=3, value=True):
    return CheckState(item_id="ON-01", checked=value, checked_on=date(2026, 9, day))


def test_not_applicable_discards_evidence_and_suggestions(rule):
    prev = run(rule, match=matched(day=2), as_of=stamp(2))
    result = run(rule, applies=False, match=matched(), check=checked(), prev=prev)
    assert (result.status, result.due, result.completed_on) == ("해당 없음", None, None)
    assert result.evidence == result.mismatch == result.suggestions == []
    assert result.days_wrong == prev.days_wrong


def test_rule_evidence_conversion_deduplication_and_candidates():
    first, last = event(1, "mail:early"), event(3, "mail:late")
    dm = Event(ts=stamp(), channel="chat", kind="dm", ref="chat:private", text="비공개")
    match = RuleMatch("ON-01", {
        "done": NodeMatch(last.ts, (last, first, first, dm)),
        "start": NodeMatch(first.ts, (first,)),
    }, (LlmCandidate("done", "done", event(2, "candidate")),))
    result = rule_evidence(match)
    assert [(e.role, e.ref) for e in result] == [
        ("done", first.ref), ("start", first.ref), ("done", last.ref)]
    for evidence in result:
        original = first if evidence.ref == first.ref else last
        assert evidence.model_dump() == dict(
            grade="A", role=evidence.role, channel=original.channel, kind=original.kind,
            ref=original.ref, ts=original.ts, title=original.title, actor=original.actor,
            source=original.source, quote=None, confidence=None)


@pytest.mark.parametrize("tier", ["auto", "partial", "manual"])
@pytest.mark.parametrize("is_checked", [False, True])
def test_checkbox_evidence(rule, tier, is_checked):
    rule["tier"] = tier
    result = checkbox_evidence(rule, checked(value=is_checked))
    if tier == "auto" or not is_checked:
        assert result is None
    else:
        assert (result.grade, result.role, result.channel, result.kind, result.ref, result.ts) == (
            "H", "done", "checklist", "checked", "checklist:ON-01", stamp(hour=0))
        assert result.quote is result.confidence is None
    assert checkbox_evidence(rule, None) is None


@pytest.mark.parametrize("role,event_day,today,status,completed", [
    ("done", 3, 3, "완료", 3), ("done", 4, 4, "늦게 완료", 4),
    (None, 3, 3, "예정", None), (None, 3, 4, "지연", None),
    ("start", 3, 3, "진행 중", None), ("start", 3, 4, "지연", None),
    ("blocker", 3, 3, "예정", None),
])
def test_status_precedence(rule, role, event_day, today, status, completed):
    result = run(rule, match=matched(role, event_day) if role else None, as_of=stamp(today))
    assert isinstance(result, ItemStatus)
    assert result.status == status
    assert result.completed_on == (date(2026, 9, completed) if completed else None)
    assert result.together == []


@pytest.mark.parametrize("counted", [False, True])
def test_composite_match_completion_uses_last_condition(rule, counted):
    events = [event(1, "early"), event(3, "late")]
    # 두 조건을 서로 다른 날짜에 만족시키는 합성 제목.
    events[0].title = "첫 조건"
    events[1].title = "마지막 조건"
    node = ({"role": "done", "count_at_least": 2} if counted else
            {"role": "done", "all_of": [{"title_contains": ["첫 조건"]},
                                           {"title_contains": ["마지막 조건"]}]})
    hit, candidates = evaluate_node(node, events, MatchContext({}, {}, item_id="ON-01"))
    result = run(rule, match=RuleMatch("ON-01", {"done": hit}, candidates))
    assert result.completed_on == DUE
    assert [e.ts.date() for e in result.evidence] == [date(2026, 9, 1), DUE]
    assert result.suggestions[0].text == "합성 업무 완료로 보임 (근거 early, 09-03). 체크할까요?"


@pytest.mark.parametrize("a_day,h_day", [(1, 3), (3, 1)])
def test_earliest_a_or_h_completion(rule, a_day, h_day):
    rule.update(tier="partial", **{"with": ["총무"]})
    result = run(rule, match=matched(day=a_day), check=checked(h_day))
    assert result.completed_on == date(2026, 9, 1)
    assert result.together == ["총무"]
    assert [e.ts for e in result.evidence] == sorted(e.ts for e in result.evidence)


@pytest.mark.parametrize("tier", ["auto", "partial", "manual"])
def test_missing_evidence_only_for_auto(rule, tier):
    rule["tier"] = tier
    result = run(rule, check=checked())
    assert result.mismatch == (["근거 확인"] if tier == "auto" else [])


@pytest.mark.parametrize("gap", [2, 3])
def test_date_difference_boundary(rule, gap):
    result = run(rule, match=matched(day=1), check=checked(1 + gap), as_of=stamp(4))
    assert result.mismatch == (["날짜 차이"] if gap > 2 else [])


@pytest.mark.parametrize("done", [False, True])
def test_blocker_order_and_suggestions(rule, done):
    start = event(1, "mail:start")
    blocker_first, blocker_next = event(2, "mail:blocker-first"), event(3, "mail:blocker-next")
    roles = {
        "start": NodeMatch(start.ts, (start,)),
        "blocker": NodeMatch(blocker_first.ts, (blocker_next, blocker_first)),
    }
    if done:
        done_first, done_next = event(3, "mail:done-first"), event(3, "mail:done-next")
        roles["done"] = NodeMatch(done_first.ts, (done_next, done_first))
    result = run(rule, match=RuleMatch("ON-01", roles, ()))
    assert result.mismatch == (["체크 제안"] if done else ["막힘 신호"])
    assert [s.action for s in result.suggestions] == (["check"] if done else ["ask"])
    assert all(s.target == "인사" and s.template is None for s in result.suggestions)
    assert all("비공개 합성 본문" not in s.text for s in result.suggestions)
    assert result.suggestions[0].text == (
        "합성 업무 완료로 보임 (근거 mail:done-first, 09-03). 체크할까요?" if done else
        "합성 업무 막힘 신호 (근거 mail:blocker-first). 인사 담당에게 확인할까요?")


def test_review_and_fix_date_actions_and_multiple_mismatches(rule):
    blocker = matched("blocker")
    result = run(rule, check=checked(), match=blocker)
    assert result.mismatch == ["근거 확인", "막힘 신호"]
    assert [s.action for s in result.suggestions] == ["review", "ask"]
    assert [s.text for s in result.suggestions] == [
        "합성 업무 체크됐지만 흔적을 못 찾음. 근거를 남겨 둘까요?",
        "합성 업무 막힘 신호 (근거 mail:1). 인사 담당에게 확인할까요?",
    ]
    fixed = run(rule, match=matched(day=1), check=checked(4), as_of=stamp(4))
    assert fixed.suggestions[0].action == "fix_date"
    assert fixed.suggestions[0].text == "합성 업무 완료일을 증거 기준 09-01로 고칠까요?"


def test_dm_and_candidates_cannot_complete(rule):
    dm = Event(ts=stamp(), channel="chat", kind="dm", ref="private")
    match = RuleMatch("ON-01", {"done": NodeMatch(dm.ts, (dm,))},
                      (LlmCandidate("done", "done", event()),))
    result = run(rule, match=match)
    assert result.status == "예정"
    assert result.evidence == result.mismatch == []


def test_cumulative_wrong_days_and_sparse_history(rule):
    first = run(rule, match=matched(day=1), as_of=stamp(1))
    second = run(rule, match=matched(day=1), as_of=stamp(2), prev=first)
    third = run(rule, match=matched(day=1), check=checked(), as_of=stamp(3), prev=second)
    assert [r.days_wrong for r in (first, second, third)] == [1, 2, 2]
    assert len(second.history) == 1
    assert [h.date for h in third.history] == [date(2026, 9, 1), DUE]
    missing = run(rule, check=checked(), prev=third)
    assert missing.days_wrong == 3


def test_same_day_history_is_replaced_and_inputs_unchanged(rule):
    check, match = checked(), matched()
    prev = run(rule)
    before = deepcopy((rule, check, match, prev))
    result = run(rule, match=match, check=check, prev=prev)
    assert len(result.history) == 1
    assert result.history[0].status == "완료"
    assert (rule, check, match, prev) == before
    assert result == run(rule, match=match, check=check, prev=prev)
    result.history[0].checked = False
    assert prev.history[0].status == "예정"
    assert prev.history[0].checked is False


@pytest.mark.parametrize("kwargs", [{"as_of": datetime(2026, 9, 3)}, {"due": None}])
def test_invalid_inputs(rule, kwargs):
    with pytest.raises(ValueError):
        run(rule, **kwargs)


@pytest.mark.parametrize("tier", ["partial", "manual"])
def test_fix_date_uses_a_completion_when_h_is_earlier(rule, tier):
    rule["tier"] = tier
    result = run(rule, match=matched(day=4), check=checked(1), as_of=stamp(4))
    assert result.completed_on == date(2026, 9, 1)
    assert result.mismatch == ["날짜 차이"]
    assert result.suggestions[0].text == "합성 업무 완료일을 증거 기준 09-04로 고칠까요?"


@pytest.mark.parametrize("tier", ["auto", "partial", "manual"])
def test_unknown_check_date_does_not_create_h_evidence(rule, tier):
    rule["tier"] = tier
    check = CheckState(item_id="ON-01", checked=True, checked_on=None)
    assert checkbox_evidence(rule, check) is None
    result = run(rule, check=check)
    assert result.status == "예정"
    assert result.evidence == []
    assert result.checkbox.checked and result.checkbox.checked_on is None
    assert result.mismatch == (["근거 확인"] if tier == "auto" else [])


@pytest.mark.parametrize("previous_wrong,current_wrong", [
    (True, True), (True, False), (False, True), (False, False),
])
def test_same_day_wrong_days_replaces_previous_contribution(rule, previous_wrong, current_wrong):
    base = run(rule, check=checked(1), as_of=stamp(1))
    prev = run(rule, match=matched(day=1), as_of=stamp(2), prev=base,
               check=checked(2, value=not previous_wrong))
    before = deepcopy(prev)
    result = run(rule, match=matched(day=1), as_of=stamp(2), prev=prev,
                 check=checked(2, value=not current_wrong))
    assert result.days_wrong == 1 + int(current_wrong)
    assert prev == before
    again = run(rule, match=matched(day=1), as_of=stamp(2), prev=result,
                check=checked(2, value=not current_wrong))
    assert again == result


def test_same_day_not_applicable_removes_wrong_contribution(rule):
    prev = run(rule, match=matched())
    result = run(rule, applies=False, prev=prev)
    assert result.days_wrong == 0
    assert result.history[-1].status == "해당 없음"


def test_future_history_is_rejected_explicitly(rule):
    prev = run(rule, as_of=stamp(4))
    before = deepcopy(prev)
    with pytest.raises(ValueError, match="ON-01.*history.*future") as error:
        run(rule, prev=prev)
    assert type(error.value) is ValueError
    assert prev == before


def test_as_of_uses_kst_date_for_status_history_and_same_day(rule):
    utc_today = datetime(2026, 9, 3, 16, tzinfo=timezone.utc)
    result = run(rule, as_of=utc_today)
    assert result.status == "지연"
    assert result.history[-1].date == date(2026, 9, 4)
    prev = run(rule, match=matched(day=3), as_of=stamp(4))
    rerun = run(rule, match=matched(day=3), as_of=utc_today, prev=prev)
    assert rerun == prev


@pytest.mark.parametrize("offset,hour,expected_day", [(0, 16, 4), (14, 1, 2)])
def test_evidence_completion_and_date_difference_use_kst(rule, offset, hour, expected_day):
    ts = datetime(2026, 9, 3, hour, tzinfo=timezone(timedelta(hours=offset)))
    e = event().model_copy(update={"ts": ts})
    match = RuleMatch("ON-01", {"done": NodeMatch(ts, (e,))}, ())
    check_day = expected_day + 3
    result = run(rule, match=match, check=checked(check_day), as_of=stamp(7))
    assert result.completed_on == date(2026, 9, expected_day)
    assert result.status == ("늦게 완료" if expected_day > 3 else "완료")
    assert result.mismatch == ["날짜 차이"]
    assert result.suggestions[0].text == (
        f"합성 업무 완료일을 증거 기준 09-{expected_day:02d}로 고칠까요?")
    assert result.evidence[0].ts == ts
    assert result.evidence[0].ts.utcoffset() == timedelta(hours=9)
    assert e.ts == ts and e.ts.utcoffset() == timedelta(hours=offset)


def test_same_day_history_reversion_removes_duplicate_row(rule):
    first = run(rule, as_of=stamp(1))
    changed = run(rule, match=matched(day=2), as_of=stamp(2), prev=first)
    before = deepcopy(changed)
    reverted = run(rule, as_of=stamp(2), prev=changed)
    assert reverted.history == first.history
    assert reverted.days_wrong == 0
    assert changed == before


@pytest.mark.parametrize("role", ["done", "start", "blocker"])
def test_b_evidence_only_changes_blocker_mismatch(rule, role):
    from recon.output import EvidenceOut
    evidence = EvidenceOut(grade="B", role=role, channel="chat", kind="space_post",
                           ref="synthetic:b", ts=stamp(), quote="합성 인용", confidence=0.9,
                           title=None, actor=None, source=None)
    plain = run(rule)
    result = run(rule, mapped=[evidence])
    assert result.evidence == [evidence]
    assert (result.status, result.completed_on, result.days_wrong) == (
        plain.status, plain.completed_on, plain.days_wrong)
    assert result.mismatch == (["막힘 신호"] if role == "blocker" else [])
    assert run(rule, applies=False, mapped=[evidence]).evidence == []
    completed = run(rule, match=matched(), mapped=[evidence])
    assert completed.mismatch == ["체크 제안"]
