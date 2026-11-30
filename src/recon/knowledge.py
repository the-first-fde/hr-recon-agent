"""E3-07: 버전별 Markdown 지식의 결정론적 로딩과 메타데이터 조회."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, ValidationInfo, field_validator

from recon.collectors import template_version_on
from recon.models import Case


KnowledgeKind = Literal["policy", "procedure", "rule", "template", "history", "glossary"]
AccessScope = Literal["llm_allowed", "code_only"]
KIND_VALUES = get_args(KnowledgeKind)
ACCESS_SCOPES = get_args(AccessScope)
ITEM_ID_RANGE = tuple(f"ON-{number:02d}" for number in range(1, 57))
CHECKLIST_DOC_ID = "onboarding-checklist"
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class _KnowledgeLoader(yaml.SafeLoader):
    """날짜를 원문 문자열로 남겨 모델에서 필드별로 엄격하게 검증한다."""


_KnowledgeLoader.add_constructor(
    "tag:yaml.org,2002:timestamp", yaml.SafeLoader.construct_scalar,
)


class KnowledgeError(ValueError):
    """경로와 필드만 보고하며 지식 본문을 노출하지 않는 로딩 오류."""


def _is_answer_source(source: str) -> bool:
    parts = source.replace("\\", "/").split("/")
    return "ground_truth" in parts or "labels.jsonl" in parts


def _check_path(path: Path) -> None:
    for candidate in (path.absolute(), path.resolve()):
        parts = candidate.parts
        if any(pair == ("data", "ground_truth") for pair in zip(parts, parts[1:])):
            raise KnowledgeError(f"{path}: path: data/ground_truth is forbidden")


class KnowledgeDoc(BaseModel):
    """지식 한 판. 기간은 [effective_from, effective_to)이며 끝은 열릴 수 있다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    kind: KnowledgeKind
    title: str
    source: str
    version: str
    effective_from: date
    effective_to: date | None = None
    item_ids: tuple[str, ...]
    access_scope: AccessScope
    body: str
    path: Path

    @field_validator("id")
    @classmethod
    def _nonempty_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("id must not be empty")
        return value

    @field_validator("source")
    @classmethod
    def _source_is_not_answer(cls, value: str) -> str:
        if _is_answer_source(value):
            raise ValueError("answer source is forbidden")
        return value

    @field_validator("effective_from", "effective_to", mode="before")
    @classmethod
    def _iso_date(cls, value: object) -> object:
        if value is None or type(value) is date:
            return value
        if isinstance(value, str) and DATE_PATTERN.fullmatch(value):
            return date.fromisoformat(value)
        raise ValueError("date must use YYYY-MM-DD")

    @field_validator("effective_to")
    @classmethod
    def _positive_interval(cls, value: date | None, info: ValidationInfo) -> date | None:
        start = info.data.get("effective_from")
        if value is not None and start is not None and value <= start:
            raise ValueError("effective_to must be after effective_from")
        return value

    @field_validator("item_ids")
    @classmethod
    def _known_items(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(item not in ITEM_ID_RANGE for item in value):
            raise ValueError("item_ids must be ON-01 through ON-56")
        return value


FRONT_MATTER_FIELDS = frozenset(KnowledgeDoc.model_fields) - {"body", "path"}


def _split_document(path: Path) -> tuple[dict, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except (OSError, UnicodeError):
        raise KnowledgeError(f"{path}: file: cannot read UTF-8 knowledge") from None
    if not lines or lines[0].strip() != "---":
        raise KnowledgeError(f"{path}: front_matter: missing opening delimiter")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise KnowledgeError(f"{path}: front_matter: missing closing delimiter")
    try:
        metadata = yaml.load("".join(lines[1:end]), Loader=_KnowledgeLoader)
    except (yaml.YAMLError, ValueError, RecursionError):
        raise KnowledgeError(f"{path}: front_matter: invalid YAML") from None
    if not isinstance(metadata, dict):
        raise KnowledgeError(f"{path}: front_matter: expected a mapping")
    return metadata, "".join(lines[end + 1:])


def parse_knowledge_file(path: Path) -> KnowledgeDoc:
    """front matter를 검증하고 본문을 보존한다. 오류에 본문을 포함하지 않는다."""
    _check_path(path)
    metadata, body = _split_document(path)
    unknown = set(metadata) - FRONT_MATTER_FIELDS
    if unknown:
        fields = ", ".join(sorted(str(key) for key in unknown))
        raise KnowledgeError(f"{path}: {fields}: unknown front matter fields")
    try:
        return KnowledgeDoc(**metadata, body=body, path=path)
    except ValidationError as error:
        fields = sorted({str(item["loc"][0]) for item in error.errors(include_input=False)})
        raise KnowledgeError(f"{path}: {', '.join(fields)}: invalid metadata") from None


@dataclass(frozen=True)
class KnowledgeBase:
    """불변 문서 집합. 조회 결과는 항상 명시적인 순서의 tuple이다."""

    docs: tuple[KnowledgeDoc, ...]

    def get(self, knowledge_id: str) -> tuple[KnowledgeDoc, ...]:
        docs = tuple(sorted(
            (doc for doc in self.docs if doc.id == knowledge_id),
            key=lambda doc: doc.effective_from,
        ))
        if not docs:
            raise KeyError(knowledge_id)
        return docs

    def effective(self, doc_id: str, day: date) -> KnowledgeDoc:
        """그날 유효한 판을 고른다. 기간 끝은 포함하지 않는다."""
        for doc in self.docs:
            if (doc.id == doc_id and doc.effective_from <= day
                    and (doc.effective_to is None or day < doc.effective_to)):
                return doc
        raise KnowledgeError(f"{doc_id}: {day.isoformat()}: no effective version")

    def version(self, doc_id: str, version: str, day: date) -> KnowledgeDoc:
        """이름으로 관측 가능한 판을 찾는다. 과거 판의 종료일은 제한하지 않는다."""
        for doc in self.docs:
            if doc.id == doc_id and doc.version == version and doc.effective_from <= day:
                return doc
        raise KnowledgeError(f"{doc_id}: {day.isoformat()}: version {version} unavailable")

    def for_item(self, item_id: str) -> tuple[KnowledgeDoc, ...]:
        return tuple(sorted(
            (doc for doc in self.docs if item_id in doc.item_ids),
            key=lambda doc: (doc.id, doc.effective_from),
        ))


def _check_versions(docs: tuple[KnowledgeDoc, ...]) -> None:
    versions: dict[tuple[str, str], KnowledgeDoc] = {}
    previous: dict[str, KnowledgeDoc] = {}
    for doc in docs:
        key = (doc.id, doc.version)
        if key in versions:
            raise KnowledgeError(f"{versions[key].path}, {doc.path}: id, version: duplicate")
        versions[key] = doc
        older = previous.get(doc.id)
        if older is not None and (
            older.effective_to is None or doc.effective_from < older.effective_to
        ):
            raise KnowledgeError(
                f"{older.path}, {doc.path}: effective_from, effective_to: overlapping periods"
            )
        previous[doc.id] = doc


def load_knowledge(root: Path) -> KnowledgeBase:
    """하위 *.md만 정렬 로드하며 첫 오류에서 전체 로딩을 실패시킨다."""
    _check_path(root)
    paths = sorted(path for path in root.rglob("*.md") if path.is_file())
    for path in paths:
        _check_path(path)
    docs = tuple(sorted(
        (parse_knowledge_file(path) for path in paths),
        key=lambda doc: (doc.id, doc.effective_from, str(doc.path)),
    ))
    _check_versions(docs)
    return KnowledgeBase(docs)


def active_items(kb: KnowledgeBase, case: Case, day: date) -> frozenset[str]:
    """케이스의 당일 양식 판에 있는 항목만 활성화한다."""
    doc = kb.version(CHECKLIST_DOC_ID, template_version_on(case, day), day)
    history = sorted(case.template_history, key=lambda entry: entry["from"])
    if history:
        # template_version_on처럼 첫 이력 이전에는 첫 판을 선택한다.
        started = date.fromisoformat(history[0]["from"])
        for entry in history:
            entry_day = date.fromisoformat(entry["from"])
            if entry_day <= day:
                started = entry_day
        if started < doc.effective_from:
            raise KnowledgeError(
                f"{CHECKLIST_DOC_ID}: {doc.version}: {started.isoformat()}: "
                f"{doc.effective_from.isoformat()}"
            )
    return frozenset(doc.item_ids)


def is_retroactive(kb: KnowledgeBase, case: Case, item_id: str, day: date) -> bool:
    """첫 양식 판에는 없고 당일 양식 판에는 있는 항목인지 판별한다."""
    current = active_items(kb, case, day)
    first = kb.version(CHECKLIST_DOC_ID, template_version_on(case, date.min), day)
    return item_id in current and item_id not in first.item_ids
