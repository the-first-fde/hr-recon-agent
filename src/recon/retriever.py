"""E4-05: 시점과 권한을 제한하는 결정론적 KMS 후보 검색."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from recon.knowledge import KnowledgeBase, KnowledgeDoc, KnowledgeKind
from recon.mapper import redact
from recon.models import Event

QUOTE_MAX: int = 60
KIND_PRIORITY: tuple[str, ...] = (
    "policy", "procedure", "rule", "template", "history", "glossary",
)
Purpose = Literal["llm", "code"]
_KST = timezone(timedelta(hours=9))


class RetrievalQuery(BaseModel):
    """메타데이터 또는 키워드 조건을 하나 이상 가진 검색 질의."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    item_ids: tuple[str, ...] = ()
    doc_ids: tuple[str, ...] = ()
    kinds: tuple[KnowledgeKind, ...] = ()
    keywords: tuple[str, ...] = ()

    @field_validator("keywords", "item_ids", "doc_ids")
    @classmethod
    def _strip_nonempty_values(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        stripped = tuple(value.strip() for value in values)
        if any(not value for value in stripped):
            raise ValueError("query values must not be blank")
        return stripped

    @model_validator(mode="after")
    def _has_condition(self) -> RetrievalQuery:
        if not any((self.item_ids, self.doc_ids, self.kinds, self.keywords)):
            raise ValueError("query must contain at least one condition")
        return self


class Candidate(BaseModel):
    """출처와 가림 처리된 인용을 가진 불변 후보. 상태 판정은 하지 않는다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: str
    kind: KnowledgeKind
    title: str
    source: str
    version: str
    effective_from: date
    effective_to: date | None
    matched_item_ids: tuple[str, ...]
    score: int
    ref: str
    quote: str = Field(max_length=QUOTE_MAX)


def _is_effective(doc: KnowledgeDoc, as_of: date) -> bool:
    return doc.effective_from <= as_of and (
        doc.effective_to is None or as_of < doc.effective_to
    )


def _score(doc: KnowledgeDoc, query: RetrievalQuery) -> int:
    title, body = doc.title.casefold(), doc.body.casefold()
    return (
        3 * len(set(doc.item_ids) & set(query.item_ids))
        + 3 * (doc.id in query.doc_ids)
        + (doc.kind in query.kinds)
        + sum(2 * (keyword in title) + (keyword in body)
              for keyword in {word.casefold() for word in query.keywords})
    )


def _quote(body: str, keywords: tuple[str, ...]) -> str:
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    words = tuple(word.casefold() for word in keywords)
    line = next(
        (line for line in lines if any(word in line.casefold() for word in words)),
        lines[0] if lines else "",
    )
    return redact(line)[:QUOTE_MAX]


def retrieve(
    kb: KnowledgeBase,
    query: RetrievalQuery,
    *,
    as_of: date,
    purpose: Purpose = "llm",
    top_k: int = 5,
    signal: Event | None = None,
) -> tuple[Candidate, ...]:
    """주어진 지식 집합에서 유효하고 권한이 있는 양수 점수 후보만 반환한다."""
    if isinstance(as_of, datetime):
        raise ValueError("as_of must be a date, not datetime")
    if top_k < 1:
        raise ValueError("top_k must be at least 1")
    if purpose not in ("llm", "code"):
        raise ValueError("purpose must be llm or code")
    if signal is not None:
        if signal.kind == "dm":
            return ()
        timestamp = signal.ts
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=_KST)
        if timestamp.astimezone(_KST).date() > as_of:
            return ()

    candidates = []
    for doc in kb.docs:
        if not _is_effective(doc, as_of):
            continue
        if purpose == "llm" and doc.access_scope == "code_only":
            continue
        score = _score(doc, query)
        if score <= 0:
            continue
        candidates.append(Candidate(
            doc_id=doc.id, kind=doc.kind, title=doc.title, source=doc.source,
            version=doc.version, effective_from=doc.effective_from,
            effective_to=doc.effective_to,
            matched_item_ids=tuple(sorted(set(doc.item_ids) & set(query.item_ids))),
            score=score, ref=f"kms:{doc.id}@{doc.version}", quote=_quote(doc.body, query.keywords),
        ))
    candidates.sort(key=lambda candidate: (
        -candidate.score, KIND_PRIORITY.index(candidate.kind), candidate.doc_id,
    ))
    return tuple(candidates[:top_k])
