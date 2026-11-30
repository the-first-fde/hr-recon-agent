"""E4-02 사전 필터와 마스킹 검증. 모든 인물과 번호는 합성 값이다."""
from datetime import date, datetime

import pytest

from recon.mapper import redact, should_map
from recon.models import Case, Event


@pytest.fixture
def case():
    return Case(
        case_id="synthetic-case", name="가상새봄",
        confirmed_on=date(2026, 9, 1), start_on=date(2026, 9, 14),
        career=False, laptop=True, first_office_day=date(2026, 9, 14),
        leader="가상리더", buddy="가상버디",
    )


@pytest.fixture
def event():
    return Event(
        ts=datetime(2026, 9, 1, 12), channel="chat", kind="dm",
        actor="가상총무", target="인사 담당자", text="가상새봄 신고 완료",
        ref="synthetic-chat",
    )


@pytest.mark.parametrize("text", [None, "", " \t\n", "\u3000"])
def test_empty_text_is_rejected(case, event, text):
    event.text = text
    assert should_map(event, case, ["가상총무"]) is False


@pytest.mark.parametrize("name", ["", " ", "\t\n", "\u3000"])
@pytest.mark.parametrize("kind", ["dm", "space_post", "space_reply"])
@pytest.mark.parametrize("case_author", [True, False])
def test_blank_case_name_is_always_rejected(case, event, name, kind, case_author):
    case.name = name
    event.kind = kind
    event.actor = name if case_author else "가상총무"
    event.target = "가상총무"
    event.text = f"신고 {name} 완료"
    assert should_map(event, case, ["가상총무"]) is False


@pytest.mark.parametrize("kind", ["dm", "space_post", "space_reply"])
def test_general_affairs_rejects_bare_string(case, event, kind, caplog, capsys):
    event.kind = kind
    event.actor = "가"
    with pytest.raises(TypeError) as error:
        should_map(event, case, "가상총무")
    assert event.text not in str(error.value)
    assert "가상총무" not in str(error.value)
    assert caplog.text == ""
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


def test_general_affairs_accepts_single_element_list_without_splitting(case, event):
    assert should_map(event, case, ["가상총무"]) is False
    event.actor = "가"
    assert should_map(event, case, ["가상총무"]) is False


@pytest.mark.parametrize("channel", ["gmail", "chat", "calendar", "notion", "form", "drive"])
def test_only_chat_is_allowed(case, event, channel):
    event.kind = "space_post"
    event.channel = channel
    assert should_map(event, case, ["가상총무"]) is (channel == "chat")


@pytest.mark.parametrize(("timestamp", "expected"), [
    ("2026-08-31T23:59:59", False),
    ("2026-09-01T00:00:00", True),
    ("2026-08-31T14:59:59+00:00", False),
    ("2026-08-31T15:00:00+00:00", True),
    ("2026-09-01T00:00:00+09:00", True),
    ("2026-09-01T00:00:00+10:00", False),
])
def test_confirmed_date_uses_kst(case, event, timestamp, expected):
    event.kind = "space_post"
    event.ts = datetime.fromisoformat(timestamp)
    assert should_map(event, case, ["가상총무"]) is expected


@pytest.mark.parametrize("counterpart", ["가상총무", "가상리더", "가상버디", "가상타인", "인사 담당자", "가상새봄", None])
@pytest.mark.parametrize("direction", ["actor", "target"])
@pytest.mark.parametrize("named", [True, False])
def test_dm_is_rejected_regardless_of_counterpart_and_case_name(case, event, counterpart, direction, named):
    event.actor, event.target = "인사 담당자", "인사 담당자"
    setattr(event, direction, counterpart)
    event.text = "가상새봄 신고 완료" if named else "신고 완료"
    assert should_map(event, case, ["가상총무"]) is False


@pytest.mark.parametrize("kind", ["space_post", "space_reply"])
@pytest.mark.parametrize(("actor", "text", "expected"), [
    ("가상새봄", "초대 메일을 못 받았습니다", True),
    ("가상타인", "가상새봄 초대 메일 확인", True),
    ("가상타인", "초대 메일 확인", False),
    (None, "가상새봄 초대 메일 확인", True),
    (None, "초대 메일 확인", False),
])
def test_space_requires_case_author_or_name(case, event, kind, actor, text, expected):
    event.kind, event.actor, event.text = kind, actor, text
    assert should_map(event, case, []) is expected


@pytest.mark.parametrize("kind", ["space_member_added", "reply", "", "unknown"])
def test_other_kinds_are_rejected(case, event, kind):
    event.kind = kind
    assert should_map(event, case, ["가상총무"]) is False


@pytest.mark.parametrize(("actor", "target", "expected"), [
    (None, None, False), (None, "가상타인", False),
    ("가상타인", None, False), (None, "가상리더", False),
    ("가상총무", None, False),
])
def test_absent_buddy_does_not_authorize_none(case, event, actor, target, expected):
    case.buddy = None
    event.actor, event.target = actor, target
    assert should_map(event, case, ["가상총무"]) is expected


@pytest.mark.parametrize("affairs_type", [list, tuple, set, frozenset])
@pytest.mark.parametrize("named", [True, False])
@pytest.mark.parametrize("kind", ["dm", "space_post", "space_reply"])
def test_filter_is_pure_and_silent(case, event, affairs_type, named, kind, caplog, capsys):
    general_affairs = affairs_type(["가상총무"])
    event.kind = kind
    event.text = "가상새봄 합성본문표식" if named else "합성본문표식"
    before = (event.model_dump(), case.model_dump(), general_affairs.copy()
              if hasattr(general_affairs, "copy") else general_affairs)
    expected = named and kind != "dm"
    assert should_map(event, case, general_affairs) is expected
    assert should_map(event, case, general_affairs) is expected
    assert (event.model_dump(), case.model_dump(), general_affairs) == before
    assert caplog.text == ""
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


# 소스에 연락처 패턴을 남기지 않도록 가짜 숫자를 조합한다.
PHONE_NUMBERS = [
    separator.join(parts)
    for parts in [("010", "0000", "0000"), ("011", "000", "0000"),
                  ("02", "000", "0000"), ("031", "0000", "0000"),
                  ("070", "0000", "0000"),
                  ("1500", "0000"), ("1600", "0000"), ("1800", "0000"),
                  ("1599", "0000"), ("1699", "0000"), ("1899", "0000")]
    for separator in ["-", "", " ", "."]
]
RESIDENT_NUMBERS = [
    "000000" + separator + first + "000000"
    for separator in ["-", ""] for first in "1234"
]
EMAIL_ADDRESSES = ["synthetic@example.com", "fake.test+tag" + "@" + "sub.example.org"] + [
    f"fake{special}test@example.com" for special in "!#$%&'*+/=?^_`{|}~-"
]
PRIVATE_VALUES = PHONE_NUMBERS + RESIDENT_NUMBERS + EMAIL_ADDRESSES


@pytest.mark.parametrize("value", PRIVATE_VALUES)
def test_redact_masks_whole_value(value):
    assert redact(f"앞 ({value}) 뒤") == "앞 ([가림]) 뒤"


@pytest.mark.parametrize("value", PHONE_NUMBERS + RESIDENT_NUMBERS)
@pytest.mark.parametrize("side", ["before", "after", "both"])
def test_numeric_boundaries_prevent_partial_masking(value, side):
    text = ("9" if side in {"before", "both"} else "") + value
    # 짧은 국번에 한 자리만 붙이면 유효한 긴 번호가 되므로 두 자리를 붙인다.
    text += "99" if side in {"after", "both"} else ""
    assert redact(text) == text


def test_redact_preserves_business_context():
    text = "가상새봄 2026-09-01 9/1 09:30 ON-38 3주 차 7명"
    assert redact(text) == text


def test_redact_conservatively_masks_unseparated_thirteen_digit_amount():
    amount = "100000" + "1" + "000000"
    assert redact(f"금액 {amount}원") == "금액 [가림]원"


@pytest.mark.parametrize("value", PRIVATE_VALUES + ["[가림]", "", "ON-38 3주 차"])
def test_redact_is_deterministic_and_idempotent(value):
    first = redact(value)
    assert redact(value) == first
    assert redact(first) == first


def test_redact_masks_multiple_types_together():
    text = " / ".join(PRIVATE_VALUES)
    assert redact(text) == " / ".join(["[가림]"] * len(PRIVATE_VALUES))
