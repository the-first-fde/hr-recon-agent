"""최신화 샘플 docs/samples/freshness/<날짜>/freshness.json 세 날짜 (11-18 · 11-19 · 11-23). E8-02.

python scripts/build_freshness_samples.py

docs/07 9절 계약 모델로만 만든다. 값은 docs/08 6절 v3.2 기준값을 따른다: 데이터팩 04 변경기록 · 00/05 보안 가이드 원문,
보충 자료 13 「정보가 바뀔 때 함께 고치는 문서」 2-2 표 · 14 「노션 수정 기록」.
  11-18  공지 메일 → 고칠 곳 7, 판정은 모두 확인 필요: 근거 정책 문서(가이드)의 item_ids 가 비어 있어
         RAG 후보일 뿐이다 (E8-03 judge_impacts). 반영: 체크리스트 양식 5 남음. 온보딩 페이지 양식 · 노션 규정 페이지
         「신규 입사자 보안 교육」(경영관리팀)은 원본이 없어 확인 필요. 소급 채다온 기한 미정(확인 필요)
  11-19  체크리스트 양식 v3.2 → 판 차이로 5곳 확정 · 반영됨(새 항목 ON-30 · ON-32 를 원본에서 찾음),
         소급 반영됨(기한 11-25). 판이 없는 두 곳은 판정 · 반영 모두 확인 필요
  11-23  11-19 와 같다
반영 확인은 제안을 만든 날부터 한다 (E8-06): checked_on 은 늘 그날이다. 원본을 볼 수 없는 곳은 「남음」으로 짐작하지 않는다.
규정 페이지를 「11-23 에도 아직 안 옮김」(13 2-2 · 04 4절 「남은 문제」)은 11-23 시점 기록이라 엔진 출력에 쓰면 사후 정보다.
그 사실은 채점 정답(E8-08)과 화면 설명에서만 쓴다 (#78 리뷰).
이미 입사한 사람의 온보딩 페이지(채다온)는 고칠 곳이 아니다: 입사 뒤에는 고치지 않고 챗으로 알린다 (13 2-2 · 14 3절).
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
RULE_PAGE, RULE_TITLE, GA = "security-training-page", "노션 규정 페이지 · 신규 입사자 보안 교육", "경영관리팀"
PAGE_TPL, PAGE_TPL_TITLE = "onboarding-page-template", "온보딩 페이지 양식 (다음 입사자용)"
PAGE_TPL_BOX = "전사 보안 수칙 공지(2026-11-18) 읽고 온보딩 스페이스에 「읽었습니다」 회신"
# E8-03 judge_impacts: RAG 후보는 근거 문서 item_ids 에 대상 항목이 있어야 확정. 정책 문서(가이드)는 item_ids 가 비어 있다
RAG_ONLY = "근거 정책 문서 ai-security-guide 의 item_ids 가 비어 있어 RAG 후보일 뿐 (대상 항목 메타데이터 없음) — 담당자 확인"
# E8-06 reflect 와 같은 사유 문구. 대상 이름은 화면이 target.title 로 따로 보여 준다
NO_SOURCE = "원본과 수정 기록이 없어 대조할 수 없음 — {owner} 확인"


def chk(method, **kw):
    base = dict(method=method, item_id=None, expect_present=None, keywords=[], fields={}, version=None, text=None)
    return ReflectionCheck(**(base | kw))


def refl(status, day, version, observed, new_id=None, reason=None):
    return Reflection(status=status, checked_on=day, observed_version=version, observed=observed,
                      new_item_id=new_id, reason=reason, decision=None)


def proposals(day: date, tpl_version: str) -> list[ChangeProposal]:
    """그날 원본 판(tpl_version)을 읽고 엔진이 냈을 제안. 반영 전(v3.1)에는 남음, v3.2 부터 반영됨."""
    done = tpl_version == "v3.2"

    def t(item_id=None, section=None, doc=TPL, title=TPL_TITLE, owner=HR, version="v3.1"):
        return Target(doc_id=doc, title=title, version=version, item_id=item_id, section=section, owner=owner)

    def p(anchor, op, target, current, proposed, check, refs, quote, reflection, retro=()):
        # 체크리스트 양식은 v3.2 가 생기면 판 차이(template_diff)로 확정된다. 그 전이나 판이 없는 문서는 RAG 후보뿐
        sure = done and target.doc_id == TPL
        return ChangeProposal(proposal_id=make_proposal_id(target.doc_id, GUIDE, anchor, op), signal_id=SIG,
                              source=GUIDE, target=target, op=op, current=current, proposed=proposed, check=check,
                              evidence_refs=[SIG, *refs], quote=quote, judgement="확정" if sure else "확인 필요",
                              reason=None if sure else RAG_ONLY, retro=list(retro), reflection=reflection)

    def retro(new_id):
        # 소급 대상 2명: 채다온(데이터팩) · 하윤슬(정상 비교 케이스, 합성 가명 · E1-06). 둘 다 11-18 에 수습 중 (12-02 팀 확정).
        # 채점 정답(데이터팩)은 채다온 1명이다 — 이 샘플은 화면 기준값이고 실측이 아니다 (docs/08 6절)
        people = (("E-15", "채다온"), ("S-01", "하윤슬"))
        if done:   # 11-19: 입사자 체크리스트도 v3.2 로 바뀌어 새 항목이 생김. 기한은 담당자가 11-25 로 정함
            return [RetroTarget(case_id=cid, name=name, item_id=new_id, due=date(2026, 11, 25), status="반영됨",
                                reason=None, evidence_refs=[f"cases:{cid}#template_history", f"rules/evidence_rules.yaml#{new_id}"])
                    for cid, name in people]
        return [RetroTarget(case_id=cid, name=name, item_id=None, due=None, status="확인 필요",
                            reason="새 항목이라 소급 기한 규칙이 없음 — 담당자가 기한을 정해야 함",
                            evidence_refs=[f"cases:{cid}#start_on", f"cases:{cid}#template_history"])
                for cid, name in people]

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
        # 13 2-2: 다음 입사자용 온보딩 페이지 양식에 체크박스 추가 (인사 담당자). 양식 페이지 원본은 데이터팩에 없고
        # 14 수정 기록에도 없다 → 만든 날부터 반영 확인을 할 수 없어 확인 필요 (코드가 짐작하지 않는다)
        p("new-1", "add", t(section="7-6 그 밖에 할 일", doc=PAGE_TPL, title=PAGE_TPL_TITLE, version=None), None,
          "체크박스 추가: " + PAGE_TPL_BOX,
          chk("text", text=PAGE_TPL_BOX), [R1, R4], Q1,   # 공지 이름만이 아니라 체크박스 문장 전체가 있어야 반영됨
          refl("확인 필요", day, None, None, reason=NO_SOURCE.format(owner=HR))),
        # 13 2-2: 공지 내용을 노션 규정 페이지 「신규 입사자 보안 교육」으로 옮기는 일은 경영관리팀 몫이다.
        # 규정 페이지도 원본 · 수정 기록이 지식에 없어(14 4절에 이 페이지 행 없음) 엔진은 관측할 수 없다 → 확인 필요.
        # check 는 text 한 문장만 담을 수 있어 「수칙 1 ~ 4 + 신청 절차」 전체를 확인하지 못한다 → BACKLOG E8-12
        p("new-1", "add", t(section="보안 수칙", doc=RULE_PAGE, title=RULE_TITLE, owner=GA, version=None), None,
          "「전사 보안 수칙 (2026-11-18)」 문단 추가: 수칙 1 ~ 4 와 새 도구 신청 절차",
          chk("text", text=Q4), [R1, R4], Q4,
          refl("확인 필요", day, None, None, reason=NO_SOURCE.format(owner=GA))),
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
