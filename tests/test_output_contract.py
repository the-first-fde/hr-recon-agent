"""출력 계약(docs/07_output_contract.md)과 모델(src/recon/output.py)이 같은 말을 하는지 (E0-05)."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from recon.models import KINDS, Event
from recon.output import (OUT_MISMATCHES, OUT_STATUSES, _MODEL_MISMATCHES, _MODEL_STATUSES,
                          CaseStatus, StatusFile)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "samples" / "status.sample.json"


@pytest.fixture
def sample() -> dict:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def test_sample_follows_contract(sample):
    StatusFile.model_validate(sample)


def test_contract_values_equal_model_enums():
    # 07 4절: 상태 · 불일치 값은 models.Status · Mismatch 와 같은 문자열
    assert set(OUT_STATUSES) == _MODEL_STATUSES
    assert set(OUT_MISMATCHES) == _MODEL_MISMATCHES


def test_schemas_are_up_to_date():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "export_schemas.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _item(sample, item_id):
    return next(i for i in sample["cases"][0]["items"] if i["item_id"] == item_id)


def test_missing_key_is_rejected(sample):
    del _item(sample, "ON-38")["suggestion"]      # 07 5절 2: 키를 빼지 않는다
    with pytest.raises(ValidationError):
        StatusFile.model_validate(sample)


def test_unknown_key_is_rejected(sample):
    _item(sample, "ON-38")["statuss"] = "완료"
    with pytest.raises(ValidationError):
        StatusFile.model_validate(sample)


def test_rechecked_is_not_a_status(sample):
    _item(sample, "ON-38")["status"] = "다시 확인 후 완료"
    with pytest.raises(ValidationError):
        StatusFile.model_validate(sample)


def test_summary_must_match_items(sample):
    sample["cases"][0]["summary"]["status"]["완료"] += 1
    with pytest.raises(ValidationError, match="summary.status"):
        StatusFile.model_validate(sample)


def test_done_needs_done_evidence(sample):
    item = _item(sample, "ON-38")
    item["evidence"] = [e for e in item["evidence"] if e["role"] != "done"]
    with pytest.raises(ValidationError, match="done 증거"):
        StatusFile.model_validate(sample)


def test_quote_is_capped(sample):
    _item(sample, "ON-38")["evidence"][1]["quote"] = "가" * 61
    with pytest.raises(ValidationError):
        StatusFile.model_validate(sample)


def test_summarize_helper(sample):
    case = CaseStatus.model_validate(sample["cases"][0])
    assert CaseStatus.summarize(case.items) == case.summary


def test_event_kind_must_match_channel():
    base = {"ts": "2026-09-03T18:20:00+09:00", "channel": "chat", "ref": "chat:dm:x"}
    Event.model_validate({**base, "kind": "dm"})
    with pytest.raises(ValidationError):
        Event.model_validate({**base, "kind": "sent"})
    assert all(KINDS.values())


def test_sample_is_not_mutated_by_validation(sample):
    before = copy.deepcopy(sample)
    StatusFile.model_validate(sample)
    assert sample == before
