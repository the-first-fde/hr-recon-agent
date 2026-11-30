"""E4-05: tmp_path 합성 지식만 사용하는 후보 검색 검증."""
import ast
from datetime import date, datetime
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

import recon.retriever as retriever
from recon.knowledge import KnowledgeBase, load_knowledge
from recon.models import Event
from recon.retriever import Candidate, RetrievalQuery, retrieve

DAY = date(2026, 11, 19)


@pytest.fixture
def knowledge_factory(tmp_path):
    def build(rows):
        for index, changes in enumerate(rows):
            meta = {
                "id": f"doc-{index}", "kind": "policy", "title": "Synthetic policy",
                "source": "synthetic/policy.md", "version": "v1",
                "effective_from": "2026-01-01", "effective_to": None,
                "item_ids": ["ON-01"], "access_scope": "llm_allowed",
            } | changes
            body = meta.pop("body", "Synthetic knowledge\n")
            (tmp_path / f"{index}.md").write_text(
                "---\n" + yaml.safe_dump(meta) + "---\n" + body, encoding="utf-8",
            )
        return load_knowledge(tmp_path)
    return build


@pytest.fixture
def versions(knowledge_factory):
    return knowledge_factory([
        {"id": "checklist", "kind": "template", "version": version,
         "effective_from": start, "effective_to": end}
        for version, start, end in [
            ("v3", "2026-07-01", "2026-09-03"),
            ("v3.1", "2026-09-03", "2026-11-19"),
            ("v3.2", "2026-11-19", None),
        ]
    ] + [
        {"id": "policy"}, {"id": "glossary", "kind": "glossary"},
        {"id": "internal", "access_scope": "code_only"},
    ])


@pytest.mark.parametrize(("day", "expected"), [
    ("2026-06-30", None), ("2026-07-01", "v3"), ("2026-09-02", "v3"),
    ("2026-09-03", "v3.1"), ("2026-11-18", "v3.1"),
    ("2026-11-19", "v3.2"), ("2027-01-01", "v3.2"),
])
def test_effective_versions(versions, day, expected):
    result = retrieve(versions, RetrievalQuery(doc_ids=("checklist",)), as_of=date.fromisoformat(day))
    assert isinstance(result, tuple)
    assert [c.version for c in result] == ([] if expected is None else [expected])


@pytest.mark.parametrize("day,version,effective_to", [
    (date(2026, 9, 2), "v3", date(2026, 9, 3)),
    (date(2026, 11, 18), "v3.1", date(2026, 11, 19)),
    (DAY, "v3.2", None),
])
def test_candidate_preserves_effective_to_and_kms_ref(versions, day, version, effective_to):
    candidate, = retrieve(versions, RetrievalQuery(doc_ids=("checklist",)), as_of=day)
    assert candidate.version == version
    assert candidate.effective_to == effective_to
    assert candidate.model_dump()["effective_to"] == effective_to
    assert candidate.ref == f"kms:checklist@{version}"


def test_scores_metadata_and_provenance(knowledge_factory):
    kb = knowledge_factory([{
        "id": "sample", "title": "ALPHA beta", "body": "alpha alpha\nBETA details",
        "item_ids": ["ON-02", "ON-01"],
    }, {"id": "irrelevant", "item_ids": [], "kind": "history"}])
    query = RetrievalQuery(item_ids=("ON-01", "ON-02"), doc_ids=("sample",),
                           kinds=("policy",), keywords=("alpha", "beta"))
    result = retrieve(kb, query, as_of=DAY)
    assert len(result) == 1
    assert result[0].model_dump() == {
        "doc_id": "sample", "kind": "policy", "title": "ALPHA beta",
        "source": "synthetic/policy.md", "version": "v1", "effective_from": date(2026, 1, 1),
        "effective_to": None, "matched_item_ids": ("ON-01", "ON-02"), "score": 16,
        "ref": "kms:sample@v1", "quote": "alpha alpha",
    }
    assert retrieve(kb, RetrievalQuery(keywords=("missing",)), as_of=DAY) == ()


@pytest.mark.parametrize("field,value,expected", [
    ("item_ids", ("ON-01",), ["policy", "checklist", "glossary"]),
    ("doc_ids", ("checklist",), ["checklist"]),
    ("kinds", ("template",), ["checklist"]),
])
def test_metadata_only(versions, field, value, expected):
    result = retrieve(versions, RetrievalQuery(**{field: value}), as_of=DAY)
    assert [c.doc_id for c in result] == expected


def test_order_and_top_k_are_independent_of_input_order(knowledge_factory):
    kinds = ("policy", "procedure", "rule", "template", "history", "glossary")
    kb = knowledge_factory([
        {"id": id_, "kind": kind, "body": "Beta match\nAlpha match"}
        for kind in reversed(kinds) for id_ in (f"z-{kind}", f"a-{kind}")
    ] + [{"id": "winner", "title": "Alpha Beta", "body": "Beta match\nAlpha match"}])
    query = RetrievalQuery(keywords=("alpha", "beta"))
    result = retrieve(kb, query, as_of=DAY, top_k=20)
    assert [c.doc_id for c in result] == ["winner"] + [
        f"{prefix}-{kind}" for kind in kinds for prefix in ("a", "z")
    ]
    reverse = retrieve(KnowledgeBase(tuple(reversed(kb.docs))),
                       RetrievalQuery(keywords=("beta", "alpha")), as_of=DAY, top_k=20)
    assert reverse == result
    assert retrieve(kb, query, as_of=DAY, top_k=2) == result[:2]


@pytest.mark.parametrize("body,keywords,expected", [
    ("\n First line\nMatching KEYWORD\n", ("keyword",), "Matching KEYWORD"),
    ("\n First line\nSecond line", ("absent",), "First line"),
    ("\n First line\nSecond line", (), "First line"),
    ("\n \t\n", (), ""),
    ("", (), ""),
    ("연락 " + "-".join(("010", "0000", "0000")) + " fake@example.com "
     + "-".join(("900101", "1234567")) + " " + "가" * 80,
     (), ("연락 [가림] [가림] [가림] " + "가" * 80)[:60]),
    ("가" * 55 + " fake@example.com", (), ("가" * 55 + " [가림]")[:60]),
])
def test_quote_selection_redaction_and_limit(knowledge_factory, body, keywords, expected):
    kb = knowledge_factory([{"body": body}])
    candidate, = retrieve(kb, RetrievalQuery(item_ids=("ON-01",), keywords=keywords), as_of=DAY)
    assert candidate.quote == expected
    assert len(candidate.quote) <= 60


def test_access_scope(versions):
    query = RetrievalQuery(doc_ids=("internal",))
    assert retrieve(versions, query, as_of=DAY) == ()
    assert retrieve(versions, query, as_of=DAY, purpose="llm") == ()
    assert [c.doc_id for c in retrieve(versions, query, as_of=DAY, purpose="code")] == ["internal"]


@pytest.mark.parametrize("kind,ts,blocked", [
    ("dm", "2026-11-19T12:00:00+09:00", True),
    ("dm", "2026-11-18T12:00:00+09:00", True),
    ("space_post", "2026-11-20T00:00:00+09:00", True),
    ("space_post", "2026-11-19T23:59:59+09:00", False),
    ("space_post", "2026-11-19T15:00:00+00:00", True),
    ("space_post", "2026-11-19T14:59:59+00:00", False),
    ("space_post", "2026-11-20T00:00:00", True),
    ("space_post", "2026-11-19T23:59:59", False),
])
def test_signal_guard(versions, kind, ts, blocked):
    signal = Event(ts=ts, channel="chat", kind=kind, ref="synthetic-event",
                   actor="가상 총무", target="가상 인사", text="가상 입사자 변경 안내")
    result = retrieve(versions, RetrievalQuery(doc_ids=("checklist",)), as_of=DAY, signal=signal)
    assert bool(result) is not blocked


def test_empty_query_and_invalid_top_k(versions):
    with pytest.raises(ValueError):
        RetrievalQuery()
    for top_k in (0, -1):
        with pytest.raises(ValueError):
            retrieve(versions, RetrievalQuery(item_ids=("ON-01",)), as_of=DAY, top_k=top_k)


@pytest.mark.parametrize("field", ["keywords", "item_ids", "doc_ids"])
@pytest.mark.parametrize("values", [("",), ("  ",), ("valid", ""), ("valid", " \t\n")])
def test_query_rejects_each_blank_value(field, values):
    with pytest.raises(ValueError):
        RetrievalQuery(kinds=("policy",), **{field: values})


@pytest.mark.parametrize("field,value", [
    ("keywords", "alpha"), ("item_ids", "ON-01"), ("doc_ids", "sample"),
])
@pytest.mark.parametrize("padding", ["leading", "trailing", "both"])
def test_query_strips_each_value_before_matching(knowledge_factory, field, value, padding):
    kb = knowledge_factory([{"id": "sample", "title": "ALPHA", "body": "First line\nalpha details"}])
    padded = {"leading": " " + value, "trailing": value + " ", "both": "\t " + value + " \n"}[padding]
    query = RetrievalQuery(**{field: (padded,)})
    assert getattr(query, field) == (value,)
    expected = retrieve(kb, RetrievalQuery(**{field: (value,)}), as_of=DAY)
    assert expected
    assert retrieve(kb, query, as_of=DAY) == expected


@pytest.mark.parametrize("timestamp", [
    "2026-11-19T00:00:00", "2026-11-19T12:00:00+09:00",
])
@pytest.mark.parametrize("empty_kb", [False, True])
def test_retrieve_rejects_datetime_as_of(versions, timestamp, empty_kb):
    kb = KnowledgeBase(()) if empty_kb else versions
    with pytest.raises(ValueError):
        retrieve(kb, RetrievalQuery(item_ids=("ON-01",)), as_of=datetime.fromisoformat(timestamp))


def test_invalid_purpose_is_rejected(versions):
    with pytest.raises(ValueError):
        retrieve(versions, RetrievalQuery(item_ids=("ON-01",)), as_of=DAY, purpose="invalid")


def test_duplicate_query_item_ids_do_not_duplicate_matches_or_score(versions):
    result = retrieve(versions, RetrievalQuery(item_ids=("ON-01", "ON-01")), as_of=DAY)
    assert result == retrieve(versions, RetrievalQuery(item_ids=("ON-01",)), as_of=DAY)
    assert result
    assert all(candidate.matched_item_ids == ("ON-01",) for candidate in result)


def test_models_are_frozen_and_candidates_have_no_judgment_fields(versions):
    query = RetrievalQuery(item_ids=("ON-01",))
    candidate = retrieve(versions, query, as_of=DAY)[0]
    assert set(Candidate.model_fields) == {
        "doc_id", "kind", "title", "source", "version", "effective_from", "effective_to",
        "matched_item_ids", "score", "ref", "quote",
    }
    with pytest.raises(ValidationError):
        query.keywords = ("changed",)
    with pytest.raises(ValidationError):
        candidate.quote = "changed"
    with pytest.raises(ValidationError):
        Candidate(**(candidate.model_dump() | {"quote": "가" * 61}))


def test_retrieval_uses_only_supplied_kb_without_io(versions, monkeypatch, capsys, caplog):
    def forbidden(*args, **kwargs):
        pytest.fail("Retrieval must not perform file I/O")
    monkeypatch.setattr("builtins.open", forbidden)
    monkeypatch.setattr(Path, "open", forbidden)
    assert retrieve(KnowledgeBase(()), RetrievalQuery(item_ids=("ON-01",)), as_of=DAY) == ()
    assert retrieve(versions, RetrievalQuery(doc_ids=("checklist",)), as_of=DAY)
    assert capsys.readouterr() == ("", "") and caplog.text == ""


def test_module_has_only_local_dependencies():
    tree = ast.parse(Path(retriever.__file__).read_text(encoding="utf-8"))
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.add(node.module)
    assert imports <= {
        "__future__", "datetime", "typing", "pydantic",
        "recon.knowledge", "recon.mapper", "recon.models",
    }
