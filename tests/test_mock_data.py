"""E1 리플레이 데이터 검사. data/mock 이 없으면 건너뛴다 (scripts/build_mock_events.py 로 만든다)."""
import csv
import json
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from recon.models import Event

ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "data" / "mock"
TRUTH = ROOT / "data" / "ground_truth" / "chae_daon_2026-11-23.csv"
CUTOFF = datetime.fromisoformat("2026-11-23T18:00:00+09:00")

pytestmark = pytest.mark.skipif(not (MOCK / "events.jsonl").exists() or not TRUTH.exists(),
                                reason="data/mock 없음: python scripts/build_mock_events.py")


def jsonl(name):
    return [json.loads(l) for l in (MOCK / name).read_text(encoding="utf-8").splitlines() if l.strip()]


@pytest.fixture(scope="module")
def events():
    return [Event.model_validate(e) for e in jsonl("events.jsonl")]


@pytest.fixture(scope="module")
def truth():
    return {r["item_id"]: r for r in csv.DictReader(TRUTH.open(encoding="utf-8"))}


def test_events_sorted_unique_and_before_cutoff(events):
    assert [e.ts for e in events] == sorted(e.ts for e in events)
    assert len({e.ref for e in events}) == len(events)
    assert all(e.ts <= CUTOFF for e in events)


def test_events_carry_no_answer_labels(events):
    # 엔진이 이름 · 문맥으로 찾아야 한다. 정답 라벨은 labels.jsonl 에만
    assert all(e.case_hint is None for e in events)
    assert all("ON-" not in (e.title or "") + (e.text or "") for e in events)


def test_every_done_auto_item_has_an_event(truth):
    rules = yaml.safe_load((ROOT / "rules" / "evidence_rules.yaml").read_text(encoding="utf-8"))["items"]
    covered = {i for l in jsonl("labels.jsonl") for i in l["items"]}
    done = {"완료", "늦게 완료", "다시 확인 후 완료"}
    missing = [r["id"] for r in rules if r["tier"] == "auto" and truth[r["id"]]["status"] in done and r["id"] not in covered]
    assert missing == []


def test_labels_point_to_real_events(events):
    refs = {e.ref for e in events}
    assert all(l["ref"] in refs for l in jsonl("labels.jsonl"))


def test_checklist_matches_truth(truth):
    checks = jsonl("checklist.jsonl")
    done = [k for k, r in truth.items() if r["status"] in {"완료", "늦게 완료", "다시 확인 후 완료"}]
    assert sorted(c["item_id"] for c in checks) == sorted(done)
    assert {c["item_id"]: c["ts"][:10] for c in checks if c["item_id"] in {"ON-15", "ON-24", "ON-38"}} == \
        {"ON-15": "2026-09-03", "ON-24": "2026-09-02", "ON-38": "2026-09-14"}


def test_distractors(events):
    ds = [Event.model_validate(e) for e in jsonl("distractors.jsonl")]
    assert len(ds) >= 5
    assert not ({d.ref for d in ds} & {e.ref for e in events})


def test_unobservable_rows_are_the_known_gaps():
    rows = jsonl("unobservable.jsonl")
    gaps = {i for u in rows if "S4" not in u["reason"] for i in u["items"]}
    # 흔적이 안 남는 줄은 사람 확인 항목 · 첫날 누락(ON-24) 뿐이어야 한다
    assert gaps <= {"ON-15", "ON-24", "ON-40", "ON-41", "ON-42"}
    # 개인 메시지(S4)는 따로 적는다. 그 항목은 다른 업무 채널 흔적이나 체크박스로 확인한다
    dms = [u for u in rows if "S4" in u["reason"]]
    assert dms and all(u["channel"] == "chat" for u in dms)
