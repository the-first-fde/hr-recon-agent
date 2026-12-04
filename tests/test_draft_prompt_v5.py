from hashlib import sha256
from pathlib import Path

from recon.drafter import PROMPT_VERSION


def test_v5_preserves_v4_and_adds_reference_restrictions():
    prompt_dir = Path(__file__).resolve().parents[1] / "prompts"
    previous = (prompt_dir / "draft_change.v4.md").read_text(encoding="utf-8")
    assert sha256(previous.encode("utf-8")).hexdigest() == (
        "ec5e614d58919c907e8753b375af63a34777993895ee6e01b42716d4cfba08ea"
    )
    current = (prompt_dir / "draft_change.v5.md").read_text(encoding="utf-8")
    assert PROMPT_VERSION == "draft_change.v5"
    marker = "[S2: Few-shot Examples]"
    old_instructions, old_examples = previous.split(marker)
    instructions, examples = current.split(marker)
    assert old_instructions in instructions
    assert examples == old_examples
    for required in (
        "할 일 · 기한 · 담당 · 완료 기준 · 항목 존재를 바꾸지 않는",
        "참고 정보만 담고 양식과 관련된 규칙 · 절차 변경이 전혀 없는 문서는 후보를 내지 않는다",
        "규칙 · 절차 변경 없이 다른 항목의 기한 · 내용 변경에 딸려 다른 행에 확인 문구 · 안내를 덧붙이는 후보는 내지 않는다",
        "규칙 · 절차 변경에서 비롯된 보강은 비고에 확인 문구를 넣는 경우를 포함해 계속 내며",
        "다른 행에 확인 문구 · 안내를 덧붙이는 후보를 내지 않는 지시보다 우선한다",
    ):
        assert required in instructions
    for forbidden in ("v3.1", "v3.2", "AI", "보안", "ON-"):
        assert forbidden not in instructions
