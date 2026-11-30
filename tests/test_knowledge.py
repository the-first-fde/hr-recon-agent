"""E3-07: 합성 지식 문서로 로더와 정답 격리를 검증한다."""
import ast
from dataclasses import FrozenInstanceError
from datetime import date
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

import recon.knowledge as knowledge
from recon.knowledge import (
    ACCESS_SCOPES, ITEM_ID_RANGE, KIND_VALUES, KnowledgeError,
    load_knowledge, parse_knowledge_file,
)

BODY = "SYNTHETIC_BODY_SENTINEL\n# Synthetic knowledge\n"
META = {
    "id": "sample-policy", "kind": "policy", "title": "Synthetic policy",
    "source": "synthetic/policy.md", "version": "v1",
    "effective_from": "2026-01-01", "effective_to": "2026-02-01",
    "item_ids": ["ON-01", "ON-56"], "access_scope": "llm_allowed",
}


def write_doc(root, name="sample.md", *, omit=(), **changes):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = META | changes
    for key in omit:
        meta.pop(key)
    path.write_text("---\n" + yaml.safe_dump(meta) + "---\n" + BODY, encoding="utf-8")
    return path


def assert_error(path, field):
    with pytest.raises(KnowledgeError) as caught:
        parse_knowledge_file(path)
    message = str(caught.value)
    assert str(path) in message
    assert field in message
    assert BODY.splitlines()[0] not in message


def test_model_values_and_immutability(tmp_path):
    path = write_doc(tmp_path)
    doc = parse_knowledge_file(path)
    assert doc.model_dump() == META | {
        "effective_from": date(2026, 1, 1), "effective_to": date(2026, 2, 1),
        "item_ids": ("ON-01", "ON-56"), "body": BODY, "path": path,
    }
    with pytest.raises(ValidationError):
        doc.title = "Changed"
    with pytest.raises(ValidationError):
        type(doc)(**(doc.model_dump() | {"unknown": "value"}))
    base = load_knowledge(tmp_path)
    with pytest.raises((FrozenInstanceError, AttributeError, ValidationError)):
        base.docs = ()


@pytest.mark.parametrize("kind", ["policy", "procedure", "rule", "template", "history", "glossary"])
@pytest.mark.parametrize("scope", ["llm_allowed", "code_only"])
def test_allowed_enums(tmp_path, kind, scope):
    doc = parse_knowledge_file(write_doc(tmp_path, kind=kind, access_scope=scope))
    assert doc.kind == kind
    assert doc.access_scope == scope
    assert kind in KIND_VALUES and scope in ACCESS_SCOPES
    assert set(ITEM_ID_RANGE) == {f"ON-{n:02d}" for n in range(1, 57)}


@pytest.mark.parametrize("field", [key for key in META if key != "effective_to"])
def test_required_fields(tmp_path, field):
    assert_error(write_doc(tmp_path, omit=(field,)), field)


@pytest.mark.parametrize(("field", "value"), [
    ("id", ""), ("id", "  "), ("id", 1), ("kind", "unknown"),
    ("title", None), ("version", 3), ("source", None),
    ("access_scope", "public"), ("extra_field", "value"),
    ("body", "injected"), ("path", "injected"),
    ("effective_from", "2026/01/01"), ("effective_from", "20260101"),
    ("effective_from", "2026-1-1"), ("effective_from", "2026-02-30"),
    ("effective_from", "2026-01-01T00:00:00"), ("effective_from", 0),
    ("effective_from", None), ("effective_to", "2026/02/01"),
    ("effective_to", "2026-01-01"), ("effective_to", "2025-12-31"),
    ("item_ids", ["ON-57"]), ("item_ids", ["ON-00"]),
    ("item_ids", ["ON-1"]), ("item_ids", "ON-01"), ("item_ids", [1]),
])
def test_invalid_metadata(tmp_path, field, value):
    assert_error(write_doc(tmp_path, **{field: value}), field)


@pytest.mark.parametrize("header", ["", "---\nid: sample\n", "---\n[invalid\n---\n", "---\n- list\n---\n"])
def test_invalid_front_matter(tmp_path, header):
    path = tmp_path / "invalid.md"
    path.write_text(header + BODY, encoding="utf-8")
    assert_error(path, "front_matter")


@pytest.mark.parametrize("value", ["9" * 5000, "[" * 1100 + "0" + "]" * 1100],
                         ids=["5000-digit-integer", "1100-level-array"])
def test_yaml_parser_exceptions_are_safe_errors(tmp_path, value, capsys, caplog):
    path = tmp_path / "invalid.md"
    path.write_text("---\ntitle: " + value + "\n---\n" + BODY, encoding="utf-8")
    with pytest.raises(KnowledgeError) as caught:
        parse_knowledge_file(path)
    assert str(caught.value) == f"{path}: front_matter: invalid YAML"
    assert caught.value.__suppress_context__
    assert caught.value.__cause__ is None
    assert capsys.readouterr() == ("", "")
    assert caplog.text == ""


def test_yaml_dates_open_end_and_empty_items(tmp_path):
    path = write_doc(tmp_path, omit=("effective_to",), item_ids=[])
    text = path.read_text().replace("'2026-01-01'", "2026-01-01")
    path.write_text(text, encoding="utf-8")
    doc = parse_knowledge_file(path)
    assert doc.effective_from == date(2026, 1, 1)
    assert doc.effective_to is None
    assert doc.item_ids == ()
    assert parse_knowledge_file(write_doc(tmp_path, effective_to=None)).effective_to is None


@pytest.mark.parametrize("value", ["2026-02-30", "2026-13-01", "2026-01-01T00:00:00Z"])
def test_invalid_unquoted_yaml_dates_are_safe_errors(tmp_path, value, capsys, caplog):
    path = write_doc(tmp_path)
    text = path.read_text().replace("'2026-01-01'", value)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(KnowledgeError) as caught:
        parse_knowledge_file(path)
    assert str(path) in str(caught.value)
    assert "effective_from" in str(caught.value)
    assert BODY.splitlines()[0] not in str(caught.value)
    assert capsys.readouterr() == ("", "")
    assert caplog.text == ""


def test_lookup_order_boundaries_gaps_and_missing(tmp_path):
    for name, version, start, end in [
        ("a.md", "v3", "2026-04-01", None),
        ("z.md", "v1", "2026-01-01", "2026-02-01"),
        ("nested/b.md", "v2", "2026-02-01", "2026-03-01"),
    ]:
        write_doc(tmp_path, name, version=version, effective_from=start, effective_to=end)
    write_doc(tmp_path, "other.md", id="aaa")
    base = load_knowledge(tmp_path)
    assert isinstance(base.get("sample-policy"), tuple)
    assert [d.version for d in base.get("sample-policy")] == ["v1", "v2", "v3"]
    expected = [
        ("aaa", date(2026, 1, 1)),
        ("sample-policy", date(2026, 1, 1)),
        ("sample-policy", date(2026, 2, 1)),
        ("sample-policy", date(2026, 4, 1)),
    ]
    for candidate in (base, knowledge.KnowledgeBase(tuple(reversed(base.docs)))):
        assert [(d.id, d.effective_from) for d in candidate.for_item("ON-01")] == expected
    assert base.for_item("ON-02") == ()
    with pytest.raises(KeyError, match="missing-id"):
        base.get("missing-id")


@pytest.mark.parametrize(("version", "start", "end"), [
    ("v1", "2026-03-01", None),
    ("v2", "2026-01-15", "2026-03-01"),
    ("v2", "2025-12-01", "2026-03-01"),
    ("v2", "2026-01-01", "2026-02-01"),
])
def test_duplicate_or_overlapping_versions(tmp_path, version, start, end):
    first = write_doc(tmp_path, "first.md")
    second = write_doc(tmp_path, "second.md", version=version, effective_from=start, effective_to=end)
    with pytest.raises(KnowledgeError) as caught:
        load_knowledge(tmp_path)
    assert str(first) in str(caught.value) and str(second) in str(caught.value)


def test_open_interval_overlaps_later_version(tmp_path):
    write_doc(tmp_path, effective_to=None)
    write_doc(tmp_path, "later.md", version="v2", effective_from="2026-03-01", effective_to=None)
    with pytest.raises(KnowledgeError):
        load_knowledge(tmp_path)


@pytest.mark.parametrize("source", [
    "ground_truth", "data/ground_truth/x.csv", "labels.jsonl",
    "synthetic/labels.jsonl", "../data/ground_truth/x.csv",
    "data\\ground_truth\\x.csv",
])
def test_reject_answer_sources(tmp_path, source):
    assert_error(write_doc(tmp_path, source=source), "source")


def test_reject_answer_paths_before_reading(tmp_path, monkeypatch):
    blocked = tmp_path / "data" / "ground_truth"
    file = blocked / "sample.md"
    def no_read(*args, **kwargs):
        pytest.fail("Blocked path must not be read")
    monkeypatch.setattr(Path, "read_text", no_read)
    for operation, path in [(load_knowledge, blocked), (parse_knowledge_file, file)]:
        with pytest.raises(KnowledgeError, match="ground_truth"):
            operation(path)


def test_symlink_to_answer_directory_is_rejected(tmp_path):
    blocked = tmp_path / "data" / "ground_truth"
    blocked.mkdir(parents=True)
    (tmp_path / "linked").symlink_to(blocked, target_is_directory=True)
    with pytest.raises(KnowledgeError):
        load_knowledge(tmp_path / "linked")


def test_nested_answer_file_is_rejected(tmp_path):
    write_doc(tmp_path, "data/ground_truth/synthetic.md")
    with pytest.raises(KnowledgeError):
        load_knowledge(tmp_path)


def test_deterministic_recursive_md_only_and_no_output(tmp_path, capsys, caplog):
    versions = {
        "a-new": ("a", "v2", "2026-02-01", None),
        "a-old": ("a", "v1", "2026-01-01", "2026-02-01"),
        "b": ("b", "v1", "2026-01-01", None),
    }
    for root, order in [
        (tmp_path / "one", ["b", "a-new", "a-old"]),
        (tmp_path / "two", ["a-old", "a-new", "b"]),
    ]:
        for name in order:
            id_, version, start, end = versions[name]
            write_doc(root, f"nested/{name}.md", id=id_, version=version,
                      effective_from=start, effective_to=end)
        (root / "ignored.txt").write_text("not knowledge")
        (root / "ignored.yaml").write_text("not knowledge")
    one, two = (load_knowledge(tmp_path / name) for name in ("one", "two"))
    for item in ("ON-01", "ON-56"):
        for base in (one, two):
            assert [(d.id, d.effective_from) for d in base.for_item(item)] == [
                ("a", date(2026, 1, 1)), ("a", date(2026, 2, 1)),
                ("b", date(2026, 1, 1)),
            ]
        assert [d.model_dump(exclude={"path"}) for d in one.for_item(item)] == [
            d.model_dump(exclude={"path"}) for d in two.for_item(item)
        ]
    assert capsys.readouterr() == ("", "")
    assert caplog.text == ""
    assert load_knowledge(tmp_path / "empty").for_item("ON-01") == ()


def test_module_has_only_local_parsing_dependencies():
    tree = ast.parse(Path(knowledge.__file__).read_text(encoding="utf-8"))
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.add(node.module)
    assert imports <= {
        "__future__", "re", "dataclasses", "datetime", "pathlib", "typing", "yaml", "pydantic",
    }
