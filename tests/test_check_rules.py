"""E2: 증거 규칙이 리플레이 데이터에서 정답 완료일을 그대로 찾는지. data/mock 이 없으면 건너뛴다."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

pytestmark = pytest.mark.skipif(not (ROOT / "data" / "mock" / "events.jsonl").exists(),
                                reason="data/mock 없음: python scripts/build_mock_events.py")


@pytest.fixture(scope="module")
def results():
    import check_rules as cr
    rules, case, events, labels, checks, truth = cr.load()
    ctx = cr.Ctx(rules, case)
    out = {}
    for item in rules["items"]:
        found, rejected = cr.evaluate(item, events, ctx, labels, checks)
        done = found.get("done", (None,))[0]
        out[item["id"]] = {
            "tier": item["tier"],
            "got": done.date().isoformat() if done else "",
            "expect": truth[item["id"]]["completed_on"],
            "rejected": [e["ref"] for e in rejected],
        }
    return out


def test_auto_items_match_truth(results):
    diffs = {k: (r["expect"], r["got"]) for k, r in results.items() if r["tier"] == "auto" and r["got"] != r["expect"]}
    assert diffs == {}


def test_only_known_gaps_differ(results):
    # ON-15 는 흔적이 없어 체크일(09-03)로만 완료를 안다. 실제 설치일(08-27)과 다른 게 정상
    # ON-38 은 총무 회신이 개인 메시지(09-03)라 읽지 않는다(docs/04 S4) → 체크일(09-14)로만 안다
    diffs = {k for k, r in results.items() if r["got"] != r["expect"]}
    assert diffs == {"ON-15", "ON-38"}


def test_dm_distractor_never_becomes_candidate(results):
    # 9/30 퇴사자 건의 「신고 완료했습니다」는 개인 메시지라 후보에도 오르지 않는다 (docs/04 S4)
    assert "dis#05" not in results["ON-38"]["rejected"]
