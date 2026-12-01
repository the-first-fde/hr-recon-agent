"""E3-05: 합성 계약 입력으로 사람용 Markdown 출력을 검증한다."""
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from recon import report
from recon.output import CaseStatus, ItemStatus, StatusFile

DAY = date(2026, 9, 3)


def item(item_id="ON-11", **changes):
    values = dict(item_id=item_id, title="가상 업무", phase="첫 주", owner="총무", together=[],
                  tier="manual", applies=True, due=date(2026, 9, 1), status="지연", completed_on=None,
                  checkbox=dict(checked=False, checked_on=None), mismatch=[], days_wrong=0,
                  evidence=[], history=[], suggestions=[])
    values.update(changes)
    return ItemStatus(**values)


def case(*items, case_id="T-1"):
    items = sorted(items, key=lambda x: x.item_id)
    return CaseStatus(case_id=case_id, name="가상 입사자", start_on=date(2026, 9, 1),
                      template_version="v3", items=items, summary=CaseStatus.summarize(items))


def status(*cases):
    return StatusFile(schema_version="1.0", as_of=datetime(2026, 9, 3, 18, tzinfo=timezone.utc),
                      runner="sample", rules_version="synthetic-v1", cases=list(cases))


def evidence():
    return dict(grade="A", role="done", channel="gmail", kind="received", ref="fake-ref",
                ts=datetime(2026, 9, 1, tzinfo=timezone.utc), title="SECRET_TITLE",
                quote="SECRET_QUOTE", actor="SECRET_ACTOR", confidence=None, source=None)


def test_render_is_deterministic_and_sorts_without_mutation():
    c = case(item("ON-12"), item("ON-11"))
    s = status(c, case(case_id="T-0"))
    before = s.model_dump()
    text = report.render(s, {})
    assert text == report.render(s, {})
    assert s.model_dump() == before
    c.items.reverse()  # 계약으로 검증된 객체라도 표시 단계에서 순서를 보장한다.
    s.cases.reverse()
    assert report.render(s, {}) == text
    assert text.index("ON-11") < text.index("ON-12")
    for heading in ("현황 표", "다이제스트", "타임라인"):
        assert text.count(f"### {heading}") == 2
    assert all(value in text for value in (s.as_of.isoformat(), "sample", "synthetic-v1"))


def test_table_escapes_cells_and_shows_all_columns():
    c = case(item(title="가상\\|업무\r\n둘째 줄", checkbox=dict(checked=True, checked_on=DAY),
                  mismatch=["근거 확인"], days_wrong=3),
             item("ON-12", applies=False, status="해당 없음", due=None))
    text = report.status_table(c)
    assert "가상\\\\\\|업무<br>둘째 줄" in text
    assert len(text.splitlines()) == 4
    assert "체크 (2026-09-03)" in text
    assert "| ON-12 |" in text and "해당 없음" in text
    for value in ("첫 주", "총무", "2026-09-01", "지연", "근거 확인", "| 3 |"):
        assert value in text


def test_digest_groups_keep_original_suggestion_text():
    kinds = [("체크 제안", "check"), ("막힘 신호", "ask"), ("근거 확인", "review"), ("날짜 차이", "fix_date")]
    suggestions = [dict(action=a, target=None, text=f"원문 {m} fake-ref", template=None) for m, a in kinds]
    text = report.digest(case(item(mismatch=[m for m, _ in kinds], suggestions=suggestions)), {})
    headings = ["체크 제안", "막힘 신호", "지연", "근거 확인", "날짜 차이", "확인 문구 초안"]
    assert [text.index(f"#### {h}") for h in headings] == sorted(text.index(f"#### {h}") for h in headings)
    for suggestion in suggestions:
        assert text.count(suggestion["text"]) == 1
        assert f"ON-11 · {suggestion['text']}" in text
    assert "ON-11 · 가상 업무 · 2026-09-01 · 총무" in text
    empty = report.digest(case(), {})
    assert empty.count("없음") == 6


@pytest.mark.parametrize("heading, action", [("체크 제안", "check"), ("막힘 신호", "ask"),
                                           ("근거 확인", "review"), ("날짜 차이", "fix_date")])
def test_digest_suggestion_lines_identify_each_item_in_order(heading, action):
    suggestion = dict(action=action, target=None, text="같은 제안 fake-ref", template=None)
    c = case(item("ON-12", suggestions=[suggestion]), item("ON-11", suggestions=[suggestion]))
    c.items.reverse()
    before = c.model_dump()
    text = report.digest(c, {})
    group = text.split(f"#### {heading}\n\n", 1)[1].split("\n\n#### ", 1)[0]
    assert group == "ON-11 · 같은 제안 fake-ref\n\nON-12 · 같은 제안 fake-ref"
    assert c.model_dump() == before


def test_real_templates_and_placeholders():
    templates = report.load_templates()
    assert len({t.template_id for t in templates.values()} - {"ask_self"}) == 7
    assert {k for k, t in templates.items() if t.template_id == "ask_self"} == {"ON-25", "ON-40", "ON-42", "ON-55"}
    text = report.digest(case(item(), item("ON-24"), item("ON-25"), item("ON-40")), templates)
    assert "2026-09-01 입사하는 가상 입사자님" in text
    assert "2026-09-01까지" in text
    assert "리더님, 버디님, 가상 입사자님" in text
    assert "본인 확인 필요: ON-25, ON-40" in text
    assert "{name}" not in text and "{leader}" not in text


@pytest.mark.parametrize("changes", [dict(status="예정"), dict(status="진행 중"), dict(tier="auto"),
                                     dict(applies=False, status="해당 없음", due=None),
                                     dict(status="완료", completed_on=date(2026, 9, 1), evidence=[evidence()])])
def test_drafts_only_for_applicable_overdue_manual_items(changes):
    text = report.digest(case(item(**changes)), report.load_templates())
    assert text.split("#### 확인 문구 초안\n", 1)[1].strip() == "없음"


def test_missing_template_has_no_draft():
    assert report.digest(case(item("ON-56")), report.load_templates()).endswith("없음")


def test_timeline_sorts_and_marks_only_later_check():
    histories = [dict(date=date(2026, 9, 1), status="완료", mismatch=["체크 제안"], checked=False),
                 dict(date=DAY, status="완료", mismatch=[], checked=True)]
    completed = item(status="완료", completed_on=date(2026, 9, 1), evidence=[evidence()],
                     checkbox=dict(checked=True, checked_on=DAY), history=histories)
    other = item("ON-12", history=[dict(date=date(2026, 9, 2), status="지연", mismatch=[], checked=False)])
    text = report.timeline(case(completed, other))
    assert text.index("09-01 · ON-11") < text.index("09-02 · ON-12") < text.index("09-03 · ON-11")
    assert "다시 확인 후 완료" not in text.splitlines()[0]
    assert "다시 확인 후 완료" in text.splitlines()[-1]
    assert "다시 확인 후 완료" not in report.timeline(case(other))


def test_evidence_private_fields_are_not_rendered():
    c = case(item(status="완료", completed_on=date(2026, 9, 1), evidence=[evidence()]))
    text = report.render(status(c), {})
    assert all(marker not in text for marker in ("SECRET_TITLE", "SECRET_QUOTE", "SECRET_ACTOR", "fake-ref"))


@pytest.mark.parametrize("content", ["", "## broken\nbody", "## ask_bad — ON-11\n", "## ask_bad — ON-11\n> {unknown}"])
def test_malformed_templates_raise(tmp_path, content):
    path = tmp_path / "templates.md"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        report.load_templates(path)


def test_write_report_recovers_from_unreadable_templates(tmp_path, monkeypatch):
    def missing():
        raise FileNotFoundError("synthetic missing template")
    monkeypatch.setattr(report, "load_templates", missing)
    path = report.report_path(DAY, tmp_path)
    report.write_report(status(case(item())), path)
    text = path.read_text(encoding="utf-8")
    assert "템플릿을 읽지 못함" in text.split("#### 확인 문구 초안", 1)[1]
    assert "### 현황 표" in text and "### 타임라인" in text
    with pytest.raises(OSError):
        report.write_report(status(case()), tmp_path)  # 쓰기 실패는 숨기지 않는다.


@pytest.mark.parametrize("malformed", [False, True])
def test_write_report_only_reads_template_and_handles_file_errors(tmp_path, monkeypatch, malformed):
    monkeypatch.chdir(tmp_path)
    if malformed:
        (tmp_path / "prompts").mkdir()
        (tmp_path / "prompts" / "ask_templates.md").write_text("## broken\nbody", encoding="utf-8")
    template_path = tmp_path / "prompts" / "ask_templates.md"
    original_loader = report.load_templates
    monkeypatch.setattr(report, "load_templates", lambda: original_loader(template_path))
    reads = []
    original_read = Path.read_text

    def read_template_only(path, *args, **kwargs):
        reads.append(path)
        assert path == template_path
        return original_read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_template_only)
    path = report.report_path(DAY, tmp_path)
    report.write_report(status(case(item())), path)
    assert reads == [template_path]
    text = original_read(path, encoding="utf-8")
    assert text.count("템플릿을 읽지 못함") == 1
    assert "ON-11 · 가상 업무 · 2026-09-01 · 총무" in text



def test_default_templates_are_independent_of_working_directory(tmp_path, monkeypatch):
    expected = report.load_templates()
    monkeypatch.chdir(tmp_path)
    # 같은 이름의 cwd 파일도 저장소 템플릿 대신 읽지 않는다.
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "ask_templates.md").write_text("## broken", encoding="utf-8")
    assert report.load_templates() == expected
    path = report.report_path(DAY, tmp_path)
    report.write_report(status(case(item())), path)
    text = path.read_text(encoding="utf-8")
    assert "노트북 준비(구매 · 초기화)" in text
    assert "템플릿을 읽지 못함" not in text


def test_digest_handles_missing_templates_in_draft_group_only():
    c = case(item())
    text = report.digest(c, None)
    before, drafts = text.split("#### 확인 문구 초안\n\n")
    assert "템플릿을 읽지 못함" not in before
    assert drafts == "템플릿을 읽지 못함"
    assert "ON-11 · 가상 업무 · 2026-09-01 · 총무" in before
    assert report._drafts(c, None) == ["템플릿을 읽지 못함"]
    assert text in report.render(status(c), None)


@pytest.mark.parametrize("newline", ["\n", "\r", "\r\n"])
def test_digest_normalizes_newlines_without_changing_other_text(newline):
    original = f"원문  두 칸{newline}#### 가짜 제목{newline}fake-ref"
    suggestion = dict(action="check", target=None, text=original, template=None)
    c = case(item(title=f"가상{newline}업무", mismatch=["체크 제안"], suggestions=[suggestion]))
    text = report.digest(c, {})
    assert "ON-11 · 원문  두 칸 #### 가짜 제목 fake-ref" in text
    assert "ON-11 · 가상 업무 · 2026-09-01 · 총무" in text
    assert "\n#### 가짜 제목" not in text
    assert c.items[0].suggestions[0].text == original
    assert len([line for line in text.splitlines() if line.startswith("#### ")]) == 6
