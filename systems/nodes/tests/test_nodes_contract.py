from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

from systems.nodes import NodeNotFoundError, Nodes, NodesError, PropertyNotFoundError


@pytest.fixture
def nodes(tmp_path: Path):
    connection = sqlite3.connect(tmp_path / "workspace.db")
    connection.execute("PRAGMA foreign_keys=ON")
    store = Nodes(connection)
    yield store
    connection.close()


def _open(path: Path) -> tuple[sqlite3.Connection, Nodes]:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys=ON")
    return connection, Nodes(connection)


@pytest.mark.parametrize("absent", [2**63, 10**5000], ids=["above-storage-range", "huge"])
def test_large_positive_ids_are_valid_but_absent(nodes: Nodes, absent: int) -> None:
    node = nodes.create_node(title="Existing")
    nodes.connect(node, node)

    assert nodes.node_exists(absent) is False
    assert nodes.inputs(absent) == []
    assert nodes.outputs(absent) == []
    nodes.delete_node(absent)
    nodes.disconnect(absent, node)
    nodes.disconnect(node, absent)

    for operation in (
        lambda: nodes.get(absent, "title", "fallback"),
        lambda: nodes.set(absent, "title", "New"),
        lambda: nodes.get_all(absent),
        lambda: nodes.get_many([node, absent], ["title"]),
        lambda: nodes.get_many([absent, node], []),
        lambda: nodes.delete_property(absent, "title"),
        lambda: nodes.connect(absent, node),
        lambda: nodes.connect(node, absent),
    ):
        with pytest.raises(NodeNotFoundError):
            operation()

    assert nodes.list_nodes() == [node]
    assert nodes.get_all(node) == {"title": "Existing"}
    assert nodes.list_edges() == [(node, node)]


@pytest.mark.parametrize("invalid", [True, 0, -1, "1", 1.0])
def test_invalid_ids_still_raise_validation_errors(nodes: Nodes, invalid) -> None:
    with pytest.raises(NodesError, match="positive integer"):
        nodes.node_exists(invalid)
    with pytest.raises(NodesError, match="positive integer"):
        nodes.disconnect(2**63, invalid)


def test_constructor_uses_borrowed_connection_and_requires_foreign_keys(
    tmp_path: Path,
) -> None:
    connection, store = _open(tmp_path / "workspace.db")
    store.create_node(title="kept")
    del store
    assert connection.execute("SELECT count(*) FROM graph_nodes").fetchone() == (1,)
    connection.close()

    disabled = sqlite3.connect(":memory:")
    try:
        with pytest.raises(sqlite3.DatabaseError, match="foreign-key"):
            Nodes(disabled)
    finally:
        disabled.close()


def test_operations_execute_no_connection_probe_sql(tmp_path: Path) -> None:
    connection, store = _open(tmp_path / "workspace.db")
    with closing(connection):
        statements: list[str] = []
        connection.set_trace_callback(statements.append)
        assert store.get_many([], ["title"]) == {}
        assert statements == []

        with store.transaction():
            first = store.create_node(title="First")
            second = store.create_node()
            assert store.node_exists(first)
            assert store.get(first, "title") == "First"
            store.set(second, "title", "Second")
            assert store.get_all(second) == {"title": "Second"}
            assert store.get_many([first], ["title"]) == {first: {"title": "First"}}
            store.connect(first, second)
            assert store.list_nodes() == [first, second]
            assert store.inputs(second) == [first]
            assert store.outputs(first) == [second]
            assert store.list_edges() == [(first, second)]
            store.disconnect(first, second)
            store.delete_property(second, "title")
            store.delete_node(second)

        assert "SELECT 1" not in statements
        assert f"SELECT 1 FROM graph_nodes WHERE id = {first}" in statements


@pytest.mark.parametrize(("method", "args"), [
    ("list_nodes", ()),
    ("list_edges", ()),
    ("create_node", ()),
    ("delete_node", (0,)),
    ("node_exists", (0,)),
    ("get", (0, "title")),
    ("set", (0, "title", "value")),
    ("get_all", (1,)),
    ("get_many", ([], [])),
    ("get_many", ([], [""])),
    ("get_many", ([0], ["title"])),
    ("delete_property", (0, "title")),
    ("connect", (0, 1)),
    ("disconnect", (0, 1)),
    ("inputs", (0,)),
    ("outputs", (0,)),
])
def test_operations_preserve_closed_connection_errors(
    tmp_path: Path, method: str, args: tuple,
) -> None:
    connection, store = _open(tmp_path / "workspace.db")
    connection.close()

    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        getattr(store, method)(*args)


def test_get_all_validates_invalid_id_before_using_closed_connection(tmp_path: Path) -> None:
    connection, store = _open(tmp_path / "workspace.db")
    connection.close()

    with pytest.raises(NodesError, match="positive integer"):
        store.get_all(0)


def test_closed_connection_rejects_transaction_entry(tmp_path: Path) -> None:
    connection, store = _open(tmp_path / "workspace.db")
    connection.close()

    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        with store.transaction():
            pytest.fail("A closed connection must not enter the transaction body")


def test_empty_get_many_checks_connection_thread(tmp_path: Path) -> None:
    connection, store = _open(tmp_path / "workspace.db")
    with closing(connection), ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(store.get_many, [], [])
        with pytest.raises(sqlite3.ProgrammingError, match="same thread"):
            future.result(timeout=5)


def test_constructor_creates_only_current_tables_and_ignores_other_tables(
    tmp_path: Path,
) -> None:
    connection = sqlite3.connect(tmp_path / "workspace.db")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("CREATE TABLE nodes_schema(marker TEXT NOT NULL)")
    connection.execute("INSERT INTO nodes_schema VALUES('leave untouched')")

    Nodes(connection)

    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_schema WHERE type='table'"
        )
    }
    assert {"graph_nodes", "graph_edges", "node_properties"} <= tables
    assert connection.execute("SELECT marker FROM nodes_schema").fetchone() == (
        "leave untouched",
    )
    connection.close()


def test_new_node_has_no_properties_and_accepts_arbitrary_text(nodes: Nodes) -> None:
    empty = nodes.create_node()
    text = "  first\n😀 café\nlast  "
    populated = nodes.create_node(
        title="", weight="-42", source_code="print('hello')",
        metadata='{"source":"agent"}', note=text,
    )
    assert nodes.get_all(empty) == {}
    assert nodes.get_all(populated) == {
        "metadata": '{"source":"agent"}', "note": text,
        "source_code": "print('hello')", "title": "", "weight": "-42",
    }


def test_missing_empty_and_explicit_fallback_are_distinct(nodes: Nodes) -> None:
    node = nodes.create_node(empty="")
    assert nodes.get(node, "empty") == ""
    assert nodes.get(node, "missing", "fallback") == "fallback"
    with pytest.raises(PropertyNotFoundError):
        nodes.get(node, "missing")
    with pytest.raises(ValueError, match="string"):
        nodes.get(node, "missing", None)


@pytest.mark.parametrize("value", [None, 0, -1, True, {}, [], 2.5])
def test_non_string_values_are_rejected(nodes: Nodes, value: object) -> None:
    node = nodes.create_node()
    with pytest.raises(ValueError, match="string"):
        nodes.set(node, "key", value)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="string"):
        nodes.create_node(key=value)  # type: ignore[arg-type]
    assert nodes.get_all(node) == {}


def test_keys_must_be_nonempty_strings(nodes: Nodes) -> None:
    node = nodes.create_node()
    for key in ("", None, 3):
        with pytest.raises(ValueError, match="non-empty string"):
            nodes.set(node, key, "value")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="non-empty string"):
        nodes.get_many([node], [""])


@pytest.mark.parametrize("operation", ["get", "get_many", "set", "delete_property", "create_node"])
def test_non_utf8_keys_raise_nodes_error(nodes: Nodes, operation: str) -> None:
    node = nodes.create_node(title="original")
    key = "\ud800"
    calls = {
        "get": lambda: nodes.get(node, key),
        "get_many": lambda: nodes.get_many([node], ["title", key]),
        "set": lambda: nodes.set(node, key, "value"),
        "delete_property": lambda: nodes.delete_property(node, key),
        "create_node": lambda: nodes.create_node(title="partial", **{key: "value"}),
    }

    with pytest.raises(NodesError):
        calls[operation]()

    assert nodes.list_nodes() == [node]
    assert nodes.get_all(node) == {"title": "original"}


@pytest.mark.parametrize("operation", ["default", "existing_default", "set", "create_node"])
def test_non_utf8_values_raise_nodes_error(nodes: Nodes, operation: str) -> None:
    node = nodes.create_node(title="original")
    value = "\udfff"
    calls = {
        "default": lambda: nodes.get(node, "missing", value),
        "existing_default": lambda: nodes.get(node, "title", value),
        "set": lambda: nodes.set(node, "title", value),
        "create_node": lambda: nodes.create_node(title="partial", invalid=value),
    }

    with pytest.raises(NodesError):
        calls[operation]()

    assert nodes.list_nodes() == [node]
    assert nodes.get_all(node) == {"title": "original"}


def test_invalid_create_preserves_work_in_an_active_transaction(nodes: Nodes) -> None:
    with nodes.transaction():
        first = nodes.create_node(title="first")
        with pytest.raises(NodesError):
            nodes.create_node(title="partial", invalid="\ud800")
        assert nodes.list_nodes() == [first]
        second = nodes.create_node(title="second")

    assert nodes.list_nodes() == [first, second]


def test_unicode_keys_values_and_empty_strings_round_trip(nodes: Nodes) -> None:
    key = "日本語😀"
    value = "α café 🎉"
    node = nodes.create_node(**{key: value})
    assert nodes.get(node, key) == value
    assert nodes.get(node, "absent", value) == value

    nodes.set(node, key, "")
    assert nodes.get_many([node], [key, "absent"]) == {node: {key: ""}}
    assert nodes.get_all(node) == {key: ""}
    nodes.delete_property(node, key)
    assert nodes.get_all(node) == {}


def test_any_property_can_be_deleted_idempotently(nodes: Nodes) -> None:
    node = nodes.create_node(type="", status="anything")
    nodes.delete_property(node, "type")
    nodes.delete_property(node, "type")
    assert nodes.get_all(node) == {"status": "anything"}


def test_selective_many_returns_only_existing_requested_properties(nodes: Nodes) -> None:
    note = "αβγ\n" * 100_000
    first = nodes.create_node(title="A", note=note, hidden="large")
    second = nodes.create_node(title="B", weight="9")
    assert nodes.get(first, "note") == note
    assert nodes.get_many([first, second], ["title", "weight"]) == {
        first: {"title": "A"}, second: {"title": "B", "weight": "9"},
    }


def test_get_uses_one_statement_for_values_defaults_and_missing_nodes(tmp_path: Path) -> None:
    connection, store = _open(tmp_path / "workspace.db")
    with closing(connection):
        empty = store.create_node()
        populated = store.create_node(title="")
        statements: list[str] = []
        connection.set_trace_callback(statements.append)

        assert store.get(populated, "title", "fallback") == ""
        assert len(statements) == 1
        statements.clear()
        assert store.get(empty, "title", "fallback") == "fallback"
        assert len(statements) == 1
        statements.clear()
        with pytest.raises(PropertyNotFoundError):
            store.get(empty, "title")
        assert len(statements) == 1
        statements.clear()
        with pytest.raises(NodeNotFoundError):
            store.get(populated + 1, "title", "fallback")
        assert len(statements) == 1


def test_get_preserves_missing_node_precedence_over_invalid_property_input(nodes: Nodes) -> None:
    existing = nodes.create_node()
    for key, default in (("", "fallback"), ("title", 42)):
        with pytest.raises(NodeNotFoundError):
            nodes.get(existing + 1, key, default)
        with pytest.raises(NodesError) as error:
            nodes.get(existing, key, default)
        assert type(error.value) is NodesError


def test_get_all_uses_one_statement_and_distinguishes_empty_from_missing(tmp_path: Path) -> None:
    connection, store = _open(tmp_path / "workspace.db")
    with closing(connection):
        empty = store.create_node()
        populated = store.create_node(title="Title", note="")
        statements: list[str] = []
        connection.set_trace_callback(statements.append)

        assert list(store.get_all(populated).items()) == [("note", ""), ("title", "Title")]
        assert len(statements) == 1
        statements.clear()
        assert store.get_all(empty) == {}
        assert len(statements) == 1
        statements.clear()
        with pytest.raises(NodeNotFoundError):
            store.get_all(populated + 1)
        assert len(statements) == 1


def test_get_many_uses_one_statement_for_nonempty_id_lists(tmp_path: Path) -> None:
    connection, store = _open(tmp_path / "workspace.db")
    with closing(connection):
        empty = store.create_node()
        unrequested = store.create_node(note="Unrequested")
        populated = store.create_node(title="")
        statements: list[str] = []
        connection.set_trace_callback(statements.append)

        ids = [populated, empty, unrequested, populated]
        assert list(store.get_many(ids, ["title", "title", "absent"]).items()) == [
            (populated, {"title": ""}), (empty, {}), (unrequested, {}),
        ]
        assert len(statements) == 1
        statements.clear()
        assert list(store.get_many(ids, []).items()) == [
            (populated, {}), (empty, {}), (unrequested, {}),
        ]
        assert len(statements) == 1
        statements.clear()
        missing = populated + 2
        with pytest.raises(NodeNotFoundError, match=f"node does not exist: {missing}$"):
            store.get_many([populated, missing, missing - 1, missing], ["title"])
        assert len(statements) == 1
        statements.clear()
        assert store.get_many([], ["title"]) == {}
        with pytest.raises(NodesError, match="non-empty string"):
            store.get_many([], [""])
        assert statements == []


def test_create_validation_is_atomic(nodes: Nodes) -> None:
    with pytest.raises(ValueError, match="string"):
        nodes.create_node(title="not inserted", invalid=3)  # type: ignore[arg-type]
    assert nodes.list_nodes() == []


def test_properties_persist_when_reopened(tmp_path: Path) -> None:
    path = tmp_path / "workspace.db"
    connection, store = _open(path)
    node = store.create_node(note=" exactly \n")
    connection.close()
    connection, reopened = _open(path)
    try:
        assert reopened.get_all(node) == {"note": " exactly \n"}
    finally:
        connection.close()

def test_node_ids_edges_and_deletion_preserve_graph_semantics(nodes: Nodes) -> None:
    first = nodes.create_node()
    second = nodes.create_node()
    nodes.connect(second, first)
    nodes.connect(first, first)
    nodes.connect(second, first)
    nodes.connect(first, second)
    assert nodes.list_edges() == [(first, first), (first, second), (second, first)]
    assert nodes.inputs(first) == [first, second]
    assert nodes.outputs(first) == [first, second]
    nodes.disconnect(first, second)
    nodes.disconnect(first, second)
    nodes.delete_node(first)
    assert nodes.list_edges() == []
    nodes.delete_node(first)
    third = nodes.create_node()
    assert third > second
    with pytest.raises(NodeNotFoundError):
        nodes.connect(first, second)


def test_transactions_commit_rollback_nest_and_may_reuse_rolled_back_id(
    nodes: Nodes,
) -> None:
    with nodes.transaction():
        first = nodes.create_node(title="A")
        with nodes.transaction():
            second = nodes.create_node(title="B")
            nodes.connect(first, second)
    assert nodes.list_edges() == [(first, second)]
    rolled_back: int | None = None
    with pytest.raises(RuntimeError):
        with nodes.transaction():
            rolled_back = nodes.create_node(title="rolled back")
            raise RuntimeError("rollback")
    replacement = nodes.create_node(title="replacement")
    assert nodes.list_nodes() == [first, second, replacement]
    assert replacement == rolled_back


def test_nodes_joins_external_transaction_without_committing(tmp_path: Path) -> None:
    connection, nodes = _open(tmp_path / "workspace.db")
    try:
        connection.execute("BEGIN")
        node = nodes.create_node(title="temporary")
        with nodes.transaction():
            nodes.set(node, "weight", "4")
        assert connection.in_transaction
        connection.rollback()
        assert nodes.list_nodes() == []
    finally:
        connection.close()
