"""문서와 이벤트 참조의 정답 표지 검사 기준."""

DOC_ANSWER_MARKERS: tuple[str, ...] = ("ground_truth/", "labels.jsonl")
EVENT_ANSWER_MARKERS: tuple[str, ...] = ("ground_truth", "labels")


def has_doc_answer_marker(*values: object) -> bool:
    """경로 구분자와 대소문자를 정규화해 문서용 표지를 검사한다."""
    return any(
        marker in ("" if value is None else str(value)).replace("\\", "/").casefold()
        for value in values for marker in DOC_ANSWER_MARKERS
    )


def has_event_answer_marker(*values: object) -> bool:
    """이벤트 참조에 쓰는 더 넓은 표지를 대소문자 구분 없이 검사한다."""
    return any(
        marker in ("" if value is None else str(value)).casefold()
        for value in values for marker in EVENT_ANSWER_MARKERS
    )
