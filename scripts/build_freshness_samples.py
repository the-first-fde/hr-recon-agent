"""최신화 샘플 docs/samples/freshness/<날짜>/freshness.json 세 날짜 (11-18 · 11-19 · 11-23). E8-02.

python scripts/build_freshness_samples.py

docs/07 9절 계약 모델로만 만든다. 값은 docs/08 6절 v3.2 기준값과 데이터팩 04 변경기록 · 00/05 보안 가이드 원문을 따른다.
  11-18  공지 메일 → 고칠 곳 6 (체크리스트 5 + 전사 위키 정보보안 1) 모두 남음, 소급 채다온 기한 미정(확인 필요)
  11-19  양식 v3.2 → 체크리스트 5 반영됨(새 항목 ON-30 · ON-32 를 원본에서 찾음), 소급 반영됨(기한 11-25), 위키 남음
  11-23  위키 아직 남음 (04 4절 「남은 문제」)
계약을 바꾸면 이 스크립트를 고치고 다시 돌린다 (CLAUDE.md 8).
"""
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from recon.output import (ChangeProposal, ChangeSignal, FreshnessFile, KnowledgeRef, Reflection,  # noqa: E402
                          ReflectionCheck, RetroTarget, Target, freshness_path, make_proposal_id, write_json)

KST = timezone(timedelta(hours=9))
OUT = ROOT / "docs" / "samples" / "freshness"
SIG = "05#8-08-1"
GUIDE = KnowledgeRef(doc_id="ai-security-guide", version="2026-11-18", effective_from=date(2026, 11, 18), effective_to=None)
R1, R4 = "kms:ai-security-guide@2026-11-18#1부-수칙1", "kms:ai-security-guide@2026-11-18#1부-수칙4"
Q1 = "개인정보와 고객사 자료는 업무에 필요한 사람에게만 공유한다"          # 가이드 1부 수칙 1 원문
Q4 = "회사가 승인하지 않은 AI · 외부 도구에 회사 정보를 넣지 않는다"       # 가이드 1부 수칙 4 원문
TPL, TPL_TITLE, HR = "onboarding-checklist", "온보딩 체크리스트 양식", "인사 담당자"
WIKI, WIKI_TITLE, GA = "wiki-security", "전사 위키 · 정보보안", "경영관리 담당"


def chk(method, **kw):
    base = dict(method=method, item_id=None, expect_present=None, keywords=[], fields={}, version=None, text=None)
    return ReflectionCheck(**(base | kw))


def refl(status, day, version, observed, new_id=None):
    return Reflection(status=status, checked_on=day, observed_version=version, observed=observed,
                      new_item_id=new_id, reason=None, decision=None)


def proposals(day: date, tpl_version: str) -> list[ChangeProposal]:
    """그날 원본 판(tpl_version)을 읽고 엔진이 냈을 제안. 반영 전(v3.1)에는 남음, v3.2 부터 반영됨."""
    done = tpl_version == "v3.2"

    def t(item_id=None, section=None, doc=TPL, title=TPL_TITLE, owner=HR, version="v3.1"):
        return Target(doc_id=doc, title=title, version=version, item_id=item_id, section=section, owner=owner)

    def p(anchor, op, target, current, proposed, check, refs, quote, reflection, retro=()):
        return ChangeProposal(proposal_id=make_proposal_id(target.doc_id, GUIDE, anchor, op), signal_id=SIG,
                              source=GUIDE, target=target, op=op, current=current, proposed=proposed, check=check,
                              evidence_refs=[SIG, *refs], quote=quote, judgement="확정", reason=None,
                              retro=list(retro), reflection=reflection)

    def retro(new_id):
        if done:   # 11-19: 채다온 체크리스트도 v3.2 로 바뀌어 새 항목이 생김. 기한은 담당자가 11-25 로 정함
            return [RetroTarget(case_id="E-15", name="채다온", item_id=new_id, due=date(2026, 11, 25), status="반영됨",
                                reason=None, evidence_refs=["cases:E-15#template_history", f"rules/evidence_rules.yaml#{new_id}"])]
        return [RetroTarget(case_id="E-15", name="채다온", item_id=None, due=None, status="확인 필요",
                            reason="새 항목이라 소급 기한 규칙이 없음 — 담당자가 기한을 정해야 함", evidence_refs=["cases:E-15#start_on", "cases:E-15#template_history"])]

    def tpl(observed_before, observed_after, new_id=None):
        return refl("반영됨", day, "v3.2", observed_after, new_id) if done \
            else refl("남음", day, "v3.1", observed_before)

    out = [
        p("ON-24", "modify", t("ON-24"), "비고: 누가 초대할지 리더와 버디가 미리 정한다 (v3.1)",
          "비고에 더함: 팀 페이지 권한은 그 업무를 하는 사람에게만 준다",
          chk("field_contains", item_id="ON-24", fields={"비고": "팀 페이지 권한은 그 업무를 하는 사람에게만 준다"}),
          [R1], Q1, tpl("비고: 누가 초대할지 리더와 버디가 미리 정한다 (v3.1)",
                        "비고: … 팀 페이지 권한은 그 업무를 하는 사람에게만 준다 (v3.2)")),
        p("ON-46", "modify", t("ON-46"), "항목: 사내 규정 읽기 (근태 · 휴가 · 복리후생) · 안내 문서: 근태 규정 · 휴가 규정 · 복리후생",
          "항목 이름에 「보안」 추가 · 안내 문서에 「신규 입사자 보안 교육」 추가",
          chk("field_contains", item_id="ON-46", fields={"항목": "보안", "안내 문서": "신규 입사자 보안 교육"}),
          [R1, R4], None, tpl("안내 문서: 근태 규정 · 휴가 규정 · 복리후생",
                              "안내 문서: … 복리후생 · 신규 입사자 보안 교육")),
        p("ON-47", "modify", t("ON-47"), "비고: (없음)", "비고: 1회차에 회사가 승인한 AI 도구를 안내한다",
          chk("field_contains", item_id="ON-47", fields={"비고": "회사가 승인한 AI 도구를 안내한다"}),
          [R4], Q4, tpl("비고: (없음)", "비고: 1회차에 회사가 승인한 AI 도구를 안내한다 (v3.2)")),
        p("new-1", "add", t(section="첫날 오전 · 공통"), None,
          "새 항목 · 담당 인사 (+입사자) · D+0: 공통 오리엔테이션에서 보안 수칙 · AI 사용 기준 안내",
          chk("new_item", keywords=["보안 수칙", "AI 사용"]), [R1, R4], Q4,
          tpl("「첫날 오전 · 공통」에 해당 항목 없음", "ON-30 공통 오리엔테이션: 보안 수칙 · AI 사용 기준", "ON-30"),
          retro("ON-30")),
        p("new-2", "add", t(section="첫날 오전 · 공통"), None,
          "새 항목 · 담당 입사자 (+인사) · D+0: 전사 보안 수칙 공지를 읽고 온보딩 스페이스에 회신",
          chk("new_item", keywords=["보안 수칙", "회신"]), [R1, R4], Q1,
          tpl("「첫날 오전 · 공통」에 해당 항목 없음", "ON-32 전사 보안 수칙 공지 읽음 회신", "ON-32"),
          retro("ON-32")),
        # 데이터팩 04 4절 「남은 문제」: 공지 내용을 노션 규정 페이지로 옮기는 일은 아직 하지 않았다 → 11-23 에도 남음
        p("new-1", "add", t(section="보안 수칙", doc=WIKI, title=WIKI_TITLE, owner=GA, version=None), None,
          "「전사 보안 수칙 (2026-11-18)」 문단 추가: 수칙 1 ~ 4 와 새 도구 신청 절차",
          chk("text", text=Q4), [R1, R4], Q4,
          refl("남음", day, None, "11-18 보안 수칙 문단 없음")),
    ]
    return sorted(out, key=lambda x: x.proposal_id)


SIGNAL = ChangeSignal(signal_id=SIG, channel="gmail", kind="received", ts=datetime(2026, 11, 18, 12, 0, tzinfo=KST),
                      title="전사 보안 수칙 공지", actor="경영관리 담당", knowledge=GUIDE, judgement="확정", reason=None)

def main() -> None:
    for day, version in ((date(2026, 11, 18), "v3.1"), (date(2026, 11, 19), "v3.2"), (date(2026, 11, 23), "v3.2")):
        ps = proposals(day, version)
        f = FreshnessFile(schema_version="1.0", as_of=datetime(day.year, day.month, day.day, 18, 0, tzinfo=KST),
                          runner="sample", rules_version=f"evidence_rules v1 · template {version}",
                          knowledge_version=f"onboarding-checklist {version} · ai-security-guide 2026-11-18",
                          signals=[SIGNAL], proposals=ps, summary=FreshnessFile.summarize([SIGNAL], ps))
        path = freshness_path(day, OUT)
        write_json(f, path)
        print(path.relative_to(ROOT))


if __name__ == "__main__":
    main()
