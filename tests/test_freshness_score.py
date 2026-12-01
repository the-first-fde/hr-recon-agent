"""E8-08 최신화 채점 (docs/05 6절). 입력은 docs/samples/freshness 와 합성 정답 · 합성 변경 기록뿐이다."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from eval import freshness_score as fs
from recon.output import read_freshness

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_freshness_truth as bt  # noqa: E402  scripts/ 는 패키지가 아니다 (test_check_rules 와 같은 방식)

SAMPLES = ROOT / "docs/samples/freshness"
V32 = "2026-11-18"


def sample(day: str):
    return read_freshness(SAMPLES / day / "freshness.json")


def change(version, item, op, basis_date, date, in_scope=True):
    return dict(version=version, date=date, doc_id="onboarding-checklist", item_id=item, op=op,
                basis="합성 근거", basis_date=basis_date, in_scope=in_scope, reflection="반영됨")


def truth(*, page_template=False):
    changes = [change("v3.1", "ON-15", "add", "2026-08-27", "2026-09-03"),
               change("v3.1", "ON-24", "modify", None, "2026-09-03", in_scope=False),
               *(change("v3.2", item, op, V32, "2026-11-19") for item, op in
                 (("ON-30", "add"), ("ON-32", "add"), ("ON-24", "modify"), ("ON-46", "modify"),
                  ("ON-47", "modify")))]
    targets = [dict(version="v3.2", basis_date=V32, doc_id="security-training-page", reflection="남음",
                    source="합성 4절")]
    if page_template:
        targets.append(dict(version="v3.2", basis_date=V32, doc_id="onboarding-page-template",
                            reflection="확인 필요", source="합성 보충"))
    retro = [dict(version="v3.1", basis_date="2026-08-27", name="채다온", item_id="ON-15"),
             *(dict(version="v3.2", basis_date=V32, name="채다온", item_id=i) for i in ("ON-30", "ON-32"))]
    return dict(changes=changes, retro=retro, targets=targets)


def results(score, metric):
    return {r.key: r.result for r in score.rows if r.metric == metric}


def test_v32_after_template_matches_and_unsure_is_hold_not_wrong():
    s = fs.score(sample("2026-11-23"), truth())
    where = results(s, "고칠 곳")
    assert [where[f"v3.2 {i}"] for i in ("ON-30 add", "ON-32 add", "ON-24 modify", "ON-46 modify",
                                         "ON-47 modify")] == ["일치"] * 5
    assert where["v3.2 security-training-page"] == "보류"   # 엔진 확인 필요 → 맞고 틀림에 넣지 않음
    assert where["v3.1 ON-15 add"] == "놓침"                 # 샘플에는 v3.1 신호가 없다
    assert results(s, "반영 확인")["v3.2 security-training-page"] == "보류"   # 정답 남음 · 엔진 확인 필요
    assert results(s, "소급 대상") == {"v3.1 채다온 ON-15": "놓침", "v3.2 채다온 ON-30": "일치",
                                    "v3.2 채다온 ON-32": "일치"}


def test_out_of_scope_rows_are_reported_not_scored():
    s = fs.score(sample("2026-11-23"), truth())
    assert s.out_of_scope == ["v3.1 ON-24 modify — 합성 근거"]
    assert not any("v3.1 ON-24" in r.key for r in s.rows)


def test_denominator_is_truth_only_and_extra_proposals_are_hold_or_false():
    s = fs.score(sample("2026-11-23"), truth())
    # 정답 없는 확인 필요 제안(온보딩 페이지 양식)은 보류로 보이지만 분모에 넣지 않는다
    assert ("고칠 곳", "보류") in {(r.metric, r.result) for r in s.rows if r.truth == fs.NO_TRUTH}
    assert s.denominator("고칠 곳") == 7 and s.counts("고칠 곳")["일치"] == 5
    sure = sample("2026-11-23")
    page = next(p for p in sure.proposals if p.target.doc_id == "onboarding-page-template")
    sure.proposals[sure.proposals.index(page)] = page.model_copy(update={"judgement": "확정", "reason": None})
    s = fs.score(sure, truth())
    assert s.counts("고칠 곳")["오탐"] == 1 and s.denominator("고칠 곳") == 7


def test_truth_unsure_target_matches_engine_unsure():
    s = fs.score(sample("2026-11-23"), truth(page_template=True))
    assert results(s, "고칠 곳")["v3.2 onboarding-page-template"] == "일치"
    assert results(s, "반영 확인")["v3.2 onboarding-page-template"] == "일치"
    assert s.denominator("고칠 곳") == 8


def test_before_new_template_reflection_truth_is_remaining():
    s = fs.score(sample("2026-11-18"), truth())
    reflection = results(s, "반영 확인")
    assert all(reflection[f"v3.2 {k}"] == "일치" for k in ("ON-30 add", "ON-24 modify"))
    assert {r.truth for r in s.rows if r.metric == "반영 확인" and r.key.startswith("v3.2 ON-")} == {"남음"}
    # 11-18 은 7곳 모두 확인 필요 → 고칠 곳은 보류 (틀림이 아님)
    assert all(v == "보류" for k, v in results(s, "고칠 곳").items() if k.startswith("v3.2"))


def test_add_without_new_item_id_pairs_in_order_and_is_marked():
    s = fs.score(sample("2026-11-18"), truth())
    row = next(r for r in s.rows if r.metric == "고칠 곳" and r.key == "v3.2 ON-30 add")
    assert row.engine.endswith("번호 미확정")


def test_change_before_signal_date_is_not_scored():
    early = truth()
    early["changes"].append(change("v9", "ON-01", "modify", "2026-12-31", "2026-12-31"))
    assert not any("v9" in r.key for r in fs.score(sample("2026-11-23"), early).rows)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """합성 저장소: 샘플을 out/replay 로, 합성 정답을 data/ground_truth 로."""
    import shutil
    shutil.copytree(SAMPLES, tmp_path / "out/replay/pipeline")
    (tmp_path / "data/ground_truth").mkdir(parents=True)
    (tmp_path / "data/ground_truth/freshness_truth.json").write_text(
        json.dumps(truth(), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(fs, "ROOT", tmp_path)
    return tmp_path


def test_cli_defaults_write_markdown_and_missing_truth_stops(repo, capsys):
    assert fs.main([]) == 0
    text = (repo / "out/freshness_score.md").read_text(encoding="utf-8")
    assert "# 최신화 채점 — 2026-11-23" in text and "| 고칠 곳 | 5/7 (71%) |" in text
    out = capsys.readouterr().out
    assert "고칠 곳: 5/7" in out and str(repo) not in out      # 로컬 절대 경로를 찍지 않는다
    (repo / "data/ground_truth/freshness_truth.json").unlink()
    assert fs.main(["--out", str(repo / "out/x.md")]) == 1
    assert not (repo / "out/x.md").exists()


@pytest.mark.parametrize("option,where", [("--run", "outside_run"), ("--truth", "outside.json"),
                                          ("--out", "data/score.md"), ("--run", "data")])
def test_cli_rejects_paths_outside_allowed_folders(repo, tmp_path_factory, capsys, option, where):
    outside = tmp_path_factory.mktemp("outside") / where if not where.startswith("data") else repo / where
    assert fs.main([option, str(outside)]) == 1
    assert "invalid_path" in capsys.readouterr().err
    assert not (repo / "out/freshness_score.md").exists()


def test_empty_engine_output_is_flagged_as_not_a_measurement(tmp_path):
    empty = sample("2026-11-23").model_copy(update={"proposals": []})
    text = fs.render(fs.score(empty, truth()), tmp_path, tmp_path / "t.json")
    assert "엔진 제안이 0건이다" in text


# ── 정답 만들기 (합성 변경 기록 — 데이터팩 원문이 아니다) ─────────────────────────

SYNTHETIC_LOG = """# 합성 변경 기록

## 1. 판별 요약

## 2. 변경 목록

| 날짜 | 판 | 근거 | 항목 ID | 변경 | 변경 전 | 변경 후 |
|---|---|---|---|---|---|---|
| 2026-09-03 | v3.1 | 합성 절차 변경 (2026-08-27 공지) | ON-15 | 추가 | (없음) | 합성 |
| 2026-09-03 | v3.1 | 합성 내부 사정 | ON-24 | 수정 | 합성 | 합성 |
| 2026-11-19 | v3.2 | 합성 공지 (2026-11-18) | ON-30 | 추가 | (없음) | 합성 |
| 2026-11-19 | v3.2 | 합성 공지 (2026-11-18) | ON-47 | 수정 | 합성 | 합성 |

## 3. 사례 1

**진행 중인 입사자 반영.** 적용 대상은 가상가람 한 명이었습니다.

## 4. 사례 2

**진행 중인 입사자 반영.** 수습 중인 가상나래에게 소급 적용했습니다.

**남은 문제.** 공지 내용을 노션 규정 페이지로 옮기는 일은 아직 하지 않았습니다.
"""


def test_truth_builder_scope_ops_retro_and_rule_page():
    t = bt.parse(SYNTHETIC_LOG)
    assert [(c["item_id"], c["op"], c["basis_date"], c["in_scope"]) for c in t["changes"]] == [
        ("ON-15", "add", "2026-08-27", True), ("ON-24", "modify", None, False),
        ("ON-30", "add", "2026-11-18", True), ("ON-47", "modify", "2026-11-18", True)]
    assert t["retro"] == [dict(version="v3.1", basis_date="2026-08-27", name="가상가람", item_id="ON-15"),
                          dict(version="v3.2", basis_date="2026-11-18", name="가상나래", item_id="ON-30")]
    assert [(x["doc_id"], x["reflection"]) for x in t["targets"]] == [("security-training-page", "남음")]


def test_truth_builder_rule_page_only_when_stated_and_supplement_needs_13(tmp_path):
    t = bt.parse(SYNTHETIC_LOG.replace("옮기는 일은 아직 하지 않았습니다", "옮겼습니다"))
    assert t["targets"] == []
    with pytest.raises(FileNotFoundError):
        bt.add_supplement(t, tmp_path)
    (tmp_path / "13_합성.md").write_text("합성", encoding="utf-8")
    assert bt.add_supplement(t, tmp_path)["targets"][-1]["reflection"] == "확인 필요"


def test_truth_builder_cli_writes_utf8_lf(tmp_path, monkeypatch):
    raw_dir = tmp_path / "data/raw/02_합성"
    raw_dir.mkdir(parents=True)
    (raw_dir / "04_합성_변경기록.md").write_text(SYNTHETIC_LOG, encoding="utf-8")
    monkeypatch.setattr(bt, "ROOT", tmp_path)
    assert bt.main([]) == 0
    raw = (tmp_path / "data/ground_truth/freshness_truth.json").read_bytes()
    assert b"\r\n" not in raw and json.loads(raw.decode("utf-8"))["changes"][0]["item_id"] == "ON-15"


@pytest.mark.parametrize("option,where", [("--src", "elsewhere/04.md"), ("--out", "out/truth.json"),
                                          ("--supplement", "data/ground_truth"), ("--out", "data/raw/t.json")])
def test_truth_builder_rejects_paths_outside_data(tmp_path, monkeypatch, capsys, option, where):
    raw_dir = tmp_path / "data/raw/02_합성"
    raw_dir.mkdir(parents=True)
    (raw_dir / "04_합성_변경기록.md").write_text(SYNTHETIC_LOG, encoding="utf-8")
    monkeypatch.setattr(bt, "ROOT", tmp_path)
    assert bt.main([option, str(tmp_path / where)]) == 1
    assert "invalid_path" in capsys.readouterr().err
    assert not (tmp_path / "data/ground_truth").exists()


def test_retro_name_needs_one_of_two_phrases():
    with pytest.raises(ValueError):
        bt._retro_name("진행 중인 입사자 반영 문단이 없음")
