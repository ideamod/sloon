"""Contract tests for the public resolver and built-in node types."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import sqlite3
import subprocess
import sys
import textwrap
from threading import Barrier, Event, current_thread
from unittest.mock import Mock

import pytest

from systems import sessions
from systems.node_types import (
    NodeContext, NodePresentationError, NodeRender, delegated_execution_node, resolve_node_type,
)
from systems.node_types.impl import resolver
from systems.nodes import Nodes


@pytest.fixture
def context(tmp_path):
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        nodes = Nodes(connection)
        yield NodeContext(nodes.create_node(), tmp_path, nodes)


def test_node_context_exposes_nodes_and_is_immutable(context, tmp_path):
    nodes = context.nodes
    assert context.workspace_path == tmp_path
    assert context.open_workspace_tab is None
    with pytest.raises(FrozenInstanceError):
        context.node_id = 2

    added = nodes.create_node(title="Created")
    nodes.connect(context.node_id, added)
    assert nodes.outputs(context.node_id) == [added]
    assert nodes.get(added, "title") == "Created"


def test_node_render_is_immutable_and_defaults_to_solid():
    render = NodeRender("Title")
    assert render.title == "Title"
    assert render.border_style == "solid"
    with pytest.raises(FrozenInstanceError):
        render.title = "Changed"


@pytest.mark.parametrize(
    "identifier",
    ["void", "text", "file", "link", "agent", "copy", "external_node", "cmd-session", "sloon-link"],
)
def test_resolver_automatically_discovers_builtin_identifiers(identifier: str) -> None:
    assert resolve_node_type(identifier).type == identifier


@pytest.mark.parametrize("inexact", ["Void", "TEXT", " text", "copy "])
def test_resolver_matching_is_exact_and_case_sensitive(inexact: str) -> None:
    assert resolve_node_type(inexact).type == "void"


def test_unknown_identifier_resolves_to_void() -> None:
    assert resolve_node_type("not-installed").type == "void"


def test_import_failures_are_not_converted_to_void(user_type_packages) -> None:
    user_type_packages(
        "broken",
        'raise RuntimeError("sentinel import failure")',
    )

    with pytest.raises(RuntimeError, match="sentinel import failure"):
        resolve_node_type("unknown")


def test_resolution_does_not_invoke_behavior(user_type_packages) -> None:
    user_type_packages(
        "probe",
        """
        class Probe:
            type = "probe"
            def render(self, context):
                raise AssertionError("render invoked during resolution")
            def execute(self, context):
                raise AssertionError("execute invoked during resolution")
            def get_agent_input(self, context):
                raise AssertionError("get_agent_input invoked during resolution")
        node_type = Probe()
        """,
    )

    assert resolve_node_type("probe").type == "probe"


@pytest.fixture
def user_type_packages(isolated_home):
    root = isolated_home / ".sloon" / "types"
    # Restore the import table after each test that loads user packages.
    previous_modules = set(sys.modules)

    def create(name: str, source: str) -> Path:
        package = root / name
        package.mkdir(parents=True)
        (package / "__init__.py").write_text(textwrap.dedent(source), encoding="utf-8")
        return package

    yield create

    for name, module in list(sys.modules.items()):
        filename = getattr(module, "__file__", None)
        if name not in previous_modules and filename and Path(filename).is_relative_to(root):
            del sys.modules[name]


CUSTOM_TYPE = """
    class Custom:
        type = "Custom"
        def render(self, context):
            raise NotImplementedError
        def execute(self, context):
            raise NotImplementedError
        def get_agent_input(self, context):
            return context.nodes.get(context.node_id, "note", "").upper()
    node_type = Custom()
"""


def test_user_package_and_builtin_resolve_through_same_api(user_type_packages, context) -> None:
    package = user_type_packages("text", "from .behavior import node_type")
    (package / "behavior.py").write_text(textwrap.dedent(CUSTOM_TYPE), encoding="utf-8")

    custom = resolve_node_type("Custom")
    assert custom.type == "Custom"
    context.nodes.set(context.node_id, "note", "Custom input")
    assert custom.get_agent_input(context) == "CUSTOM INPUT"
    assert context.nodes.get(context.node_id, "note") == "Custom input"
    assert resolve_node_type("text").type == "text"
    assert resolve_node_type("custom") is resolve_node_type("void")
    assert resolve_node_type("unknown") is resolve_node_type("void")


def test_registry_discovers_once_and_package_changes_require_restart(
    user_type_packages, monkeypatch,
) -> None:
    modified = user_type_packages("modified", CUSTOM_TYPE)
    removed = user_type_packages("removed", CUSTOM_TYPE.replace('"Custom"', '"Removed"'))
    discover = Mock(wraps=resolver._discover_node_types)
    monkeypatch.setattr(resolver, "_discover_node_types", discover)

    text = resolve_node_type("text")
    custom = resolve_node_type("Custom")
    old_type = resolve_node_type("Removed")
    void = resolve_node_type("void")
    assert resolve_node_type("unknown") is void

    user_type_packages("added", CUSTOM_TYPE.replace('"Custom"', '"Added"'))
    (modified / "__init__.py").write_text(
        textwrap.dedent(CUSTOM_TYPE.replace('"Custom"', '"Modified"')), encoding="utf-8",
    )
    (removed / "__init__.py").unlink()

    assert resolve_node_type("text") is text
    assert resolve_node_type("Custom") is custom
    assert resolve_node_type("Removed") is old_type
    assert resolve_node_type("Added") is void
    assert resolve_node_type("Modified") is void
    discover.assert_called_once_with()

    subprocess.run(
        [sys.executable, "-B", "-c", textwrap.dedent("""
            from systems.node_types import resolve_node_type

            assert resolve_node_type("Added").type == "Added"
            assert resolve_node_type("Modified").type == "Modified"
            assert resolve_node_type("Custom").type == "void"
            assert resolve_node_type("Removed").type == "void"
        """)],
        check=True,
        cwd=Path(__file__).resolve().parents[3],
    )


def test_concurrent_first_lookups_share_registry_initialization(monkeypatch) -> None:
    start = Barrier(4)
    discover_started = Event()
    finish_discovery = Event()
    original_discover = resolver._discover_node_types

    def discover():
        discover_started.set()
        assert finish_discovery.wait(timeout=5)
        return original_discover()

    def lookup(identifier):
        start.wait(timeout=5)
        return resolve_node_type(identifier).type

    discover_once = Mock(side_effect=discover)
    monkeypatch.setattr(resolver, "_discover_node_types", discover_once)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(lookup, identifier)
            for identifier in ("text", "file", "void", "missing")
        ]
        assert discover_started.wait(timeout=5)
        finish_discovery.set()
        assert [future.result(timeout=5) for future in futures] == ["text", "file", "void", "void"]

    discover_once.assert_called_once_with()


def test_failed_registry_initialization_does_not_publish_partial_results(user_type_packages) -> None:
    broken = user_type_packages("broken", 'raise RuntimeError("sentinel import failure")')

    with pytest.raises(RuntimeError, match="sentinel import failure"):
        resolve_node_type("text")

    (broken / "__init__.py").unlink()
    user_type_packages("custom", CUSTOM_TYPE)
    assert resolve_node_type("Custom").type == "Custom"
    assert resolve_node_type("text").type == "text"


def test_missing_user_directory_is_allowed(isolated_home) -> None:
    assert not (isolated_home / ".sloon" / "types").exists()
    assert resolve_node_type("text").type == "text"
    assert resolve_node_type("unknown") is resolve_node_type("void")


@pytest.mark.parametrize("across_locations", [False, True])
def test_duplicate_user_identifiers_are_rejected(
    user_type_packages, across_locations: bool,
) -> None:
    if across_locations:
        user_type_packages("custom", CUSTOM_TYPE.replace('"Custom"', '"text"'))
        identifier = "text"
    else:
        user_type_packages("first", CUSTOM_TYPE)
        user_type_packages("second", CUSTOM_TYPE)
        identifier = "Custom"

    with pytest.raises(ValueError, match=f"duplicate node type identifier: '{identifier}'"):
        resolve_node_type("unknown")


@pytest.mark.parametrize(
    "source",
    [
        "",
        "node_type = object()",
        CUSTOM_TYPE.replace("def execute", "def other"),
        CUSTOM_TYPE.replace("def get_agent_input", "def other"),
        CUSTOM_TYPE.replace('"Custom"', "42"),
    ],
)
def test_invalid_user_implementation_is_rejected(user_type_packages, source: str) -> None:
    user_type_packages("invalid", source)

    with pytest.raises(TypeError):
        resolve_node_type("unknown")


@pytest.mark.parametrize("identifier", ["void", "text", "file", "link"])
@pytest.mark.parametrize(
    ("properties", "combined", "note"),
    [
        ({"param": " path ", "note": " Line 1\nLine 2 "}, " path \n Line 1\nLine 2 ", " Line 1\nLine 2 "),
        ({"param": "only param"}, "only param", ""),
        ({"note": "only note"}, "only note", "only note"),
        ({"param": "", "note": ""}, "", ""),
        ({}, "", ""),
    ],
)
def test_builtin_agent_input_returns_only_requested_properties(context, identifier, properties, combined, note):
    nodes = context.nodes
    stored = {"type": identifier, "title": "Ignored title", "tags": "ignored", **properties}
    for key, value in stored.items():
        nodes.set(context.node_id, key, value)

    expected = combined if identifier in ("file", "link") else note
    assert resolve_node_type(identifier).get_agent_input(context) == expected
    assert nodes.get_all(context.node_id) == stored
    assert nodes.list_nodes() == [context.node_id]
    assert nodes.list_edges() == []


def test_link_opens_current_param_as_one_operand_without_waiting_in_control(context, monkeypatch):
    link = resolve_node_type("link")
    nodes = context.nodes
    nodes.set(context.node_id, "title", "Project link")
    neighbor = nodes.create_node()
    nodes.connect(context.node_id, neighbor)

    wait_called = Event()
    waiting_threads = []

    def wait():
        waiting_threads.append(current_thread())
        wait_called.set()

    launch = Mock(return_value=Mock(wait=wait))
    session_execute = Mock()
    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr(sessions, "execute", session_execute)

    for param in ("https://example.com/a path?value=$name&other='x'", "-file name; $(echo literal) "):
        nodes.set(context.node_id, "param", param)
        stored = nodes.get_all(context.node_id)
        assert link.render(context) == NodeRender("Project link", "solid")
        assert link.get_agent_input(context) == param
        launch.assert_not_called()

        assert link.execute(context) is None

        launch.assert_called_once()
        assert launch.call_args.args == (["open", "--", param],)
        assert launch.call_args.kwargs.get("shell", False) is False
        assert wait_called.wait(timeout=5)
        assert waiting_threads[-1] is not current_thread()
        assert nodes.get_all(context.node_id) == stored
        assert nodes.list_nodes() == [context.node_id, neighbor]
        assert nodes.list_edges() == [(context.node_id, neighbor)]
        launch.reset_mock()
        wait_called.clear()

    session_execute.assert_not_called()


@pytest.mark.parametrize("properties", [{}, {"param": ""}])
def test_link_with_missing_or_empty_param_does_not_launch(context, monkeypatch, properties):
    for key, value in properties.items():
        context.nodes.set(context.node_id, key, value)
    launch = Mock()
    monkeypatch.setattr(subprocess, "Popen", launch)

    assert resolve_node_type("link").execute(context) is None

    launch.assert_not_called()
    assert context.nodes.get_all(context.node_id) == properties


@pytest.mark.parametrize(
    "identifier",
    ["agent", "cmd", "cmd-session", "cmd-terminal", "container", "copy", "sloon-link", "sloon-link-tmux"],
)
def test_other_builtins_provide_no_agent_input_or_read_node_data(tmp_path, identifier):
    nodes = Mock(spec=Nodes)
    assert resolve_node_type(identifier).get_agent_input(NodeContext(1, tmp_path, nodes)) == ""
    assert nodes.mock_calls == []


def test_sloon_link_requires_tab_capability_and_renders_stored_title(context):
    context.nodes.set(context.node_id, "param", "/target.sloon")
    context.nodes.set(context.node_id, "title", "Target workspace")
    node_type = resolve_node_type("sloon-link")

    assert node_type.render(context) == NodeRender("Target workspace", "dashed")
    with pytest.raises(RuntimeError, match="requires an application that supports workspace tabs"):
        node_type.execute(context)


def test_sloon_link_reads_current_parameter_and_expands_home(context):
    context.nodes.set(context.node_id, "param", "  ~/shared workspace.sloon\n")
    open_tab = Mock()
    execution_context = replace(context, open_workspace_tab=open_tab)

    resolve_node_type("sloon-link").execute(execution_context)

    open_tab.assert_called_once_with(Path.home() / "shared workspace.sloon")


@pytest.mark.parametrize("type_name", ["void", "future-type"])
def test_void_presentation_and_default_resolution_leave_nodes_unchanged(context, type_name):
    nodes = context.nodes
    nodes.set(context.node_id, "type", type_name)
    nodes.set(context.node_id, "title", "Ignored")

    node_type = resolve_node_type(type_name)
    assert node_type.type == "void"
    assert node_type.render(context) == NodeRender("", "solid")
    assert node_type.execute(context) is None
    assert nodes.list_nodes() == [context.node_id]
    assert nodes.list_edges() == []
    assert nodes.get_all(context.node_id) == {"type": type_name, "title": "Ignored"}


def test_text_renders_current_title_without_mutating_nodes(context):
    nodes = context.nodes
    nodes.set(context.node_id, "param", "Ignored")
    text = resolve_node_type("text")
    assert text.render(context) == NodeRender("")

    for title in ("Before", "After"):
        nodes.set(context.node_id, "title", title)
        assert text.render(context) == NodeRender(title)
        assert nodes.get_all(context.node_id) == {"param": "Ignored", "title": title}
        assert nodes.list_nodes() == [context.node_id]
        assert nodes.list_edges() == []


def test_cmd_session_renders_current_title_without_mutating_nodes(context):
    node_type = resolve_node_type("cmd-session")
    nodes = context.nodes
    nodes.set(context.node_id, "param", "printf test")
    nodes.set(context.node_id, "note", "User notes")
    assert node_type.render(context) == NodeRender("")

    for title in ("Run command", "Updated"):
        nodes.set(context.node_id, "title", title)
        stored = nodes.get_all(context.node_id)
        assert node_type.render(context) == NodeRender(title, "solid")
        assert nodes.get_all(context.node_id) == stored


def test_cmd_session_delegates_current_argv_and_workspace_parent(context, tmp_path, monkeypatch):
    workspace = tmp_path / "nested" / "work.sloon"
    context = replace(context, workspace_path=workspace)
    node_type = resolve_node_type("cmd-session")
    launch = Mock(return_value=None)
    monkeypatch.setattr(sessions, "execute", launch)

    for param, argv in (
        (r'''printf '%s\n' "two words" '' escaped\ space $HOME ; | > *.txt''',
         ["printf", r"%s\n", "two words", "", "escaped space", "$HOME", ";", "|", ">", "*.txt"]),
        ("pwd", ["pwd"]),
    ):
        context.nodes.set(context.node_id, "param", param)
        stored = context.nodes.get_all(context.node_id)
        assert node_type.execute(context) is None
        launch.assert_called_once_with(
            workspace_path=workspace, node_id=context.node_id, command=argv, cwd=workspace.parent,
        )
        assert context.nodes.get_all(context.node_id) == stored
        launch.reset_mock()


@pytest.mark.parametrize(
    ("param", "message"),
    [
        (None, "Empty cmd-session command"),
        ("", "Empty cmd-session command"),
        (" \t\n", "Empty cmd-session command"),
        ("'' arg", "Empty cmd-session command"),
        ('printf "unterminated', "No closing quotation"),
        ("printf trailing\\", "No escaped character"),
    ],
)
def test_cmd_session_rejects_invalid_commands_before_delegating(context, monkeypatch, param, message):
    node_type = resolve_node_type("cmd-session")
    launch = Mock()
    monkeypatch.setattr(sessions, "execute", launch)
    if param is not None:
        context.nodes.set(context.node_id, "param", param)
    stored = context.nodes.get_all(context.node_id)

    with pytest.raises(ValueError, match=message):
        node_type.execute(context)

    launch.assert_not_called()
    assert context.nodes.get_all(context.node_id) == stored


def test_cmd_session_propagates_sessions_errors(context, monkeypatch):
    node_type = resolve_node_type("cmd-session")
    error = RuntimeError("Sessions requires a calling tmux pane")
    monkeypatch.setattr(sessions, "execute", Mock(side_effect=error))
    context.nodes.set(context.node_id, "param", "pwd")
    stored = context.nodes.get_all(context.node_id)

    with pytest.raises(RuntimeError) as raised:
        node_type.execute(context)

    assert raised.value is error
    assert context.nodes.get_all(context.node_id) == stored


def test_copy_inherits_current_target_title_without_copying_edges(context):
    nodes = context.nodes
    target = nodes.create_node(type="text", title="Before", note="Keep")
    unrelated = nodes.create_node()
    nodes.connect(unrelated, target)
    nodes.connect(target, unrelated)
    param = "0" * 5000 + str(target)
    nodes.set(context.node_id, "type", "copy")
    nodes.set(context.node_id, "param", param)
    copy = resolve_node_type("copy")

    assert copy.render(context) == NodeRender("Before", "dashed")
    nodes.set(target, "title", "After")
    assert copy.render(context) == NodeRender("After", "dashed")
    assert nodes.list_nodes() == [context.node_id, target, unrelated]
    assert nodes.list_edges() == [(target, unrelated), (unrelated, target)]
    assert nodes.get_all(context.node_id) == {"type": "copy", "param": param}
    assert nodes.get_all(target) == {"type": "text", "title": "After", "note": "Keep"}
    assert nodes.get_all(unrelated) == {}


@pytest.mark.parametrize("direction", ["incoming", "outgoing", "both"])
def test_external_node_resolves_distinct_container_neighbors_by_exact_tag(context, direction):
    nodes = context.nodes
    container = nodes.create_node(type="container")
    tag = " α,b "
    target = nodes.create_node(
        type="link", tags=tag, title="Target title", param="https://example.com", note="Keep whitespace ",
    )
    nonmatching = nodes.create_node(tags=tag.strip())
    nodes.connect(container, nonmatching)
    if direction in ("incoming", "both"):
        nodes.connect(target, container)
    if direction in ("outgoing", "both"):
        nodes.connect(container, target)
    for key, value in {
        "type": "external_node", "container_id": str(container),
        "title": "Own title", "param": tag,
    }.items():
        nodes.set(context.node_id, key, value)
    renderer = resolve_node_type("external_node")
    before = {node: nodes.get_all(node) for node in nodes.list_nodes()}
    edges = nodes.list_edges()

    assert renderer.render(context) == NodeRender(f"tag:{tag}", "tilde", override_title=True)
    assert renderer.get_agent_input(context) == (
        f"External node:\nTag: {tag}\nNode ID: {target}\n\nhttps://example.com\nKeep whitespace "
    )
    assert renderer.execute(context) is None
    assert {node: nodes.get_all(node) for node in nodes.list_nodes()} == before
    assert nodes.list_edges() == edges


def test_external_node_recomputes_missing_and_ambiguous_references_in_nested_container(context):
    nodes = context.nodes
    outer = nodes.create_node(type="container")
    inner = nodes.create_node(type="container", container_id=str(outer))
    ancestor_neighbor = nodes.create_node(tags="match")
    first = nodes.create_node(tags="Match")
    second = nodes.create_node(tags="match")
    nodes.connect(outer, ancestor_neighbor)
    nodes.connect(inner, first)
    nodes.set(context.node_id, "param", "match")
    nodes.connect(context.node_id, second)
    renderer = resolve_node_type("external_node")
    error = NodeRender("tag:match", "tilde_error", override_title=True)
    valid = NodeRender("tag:match", "tilde", override_title=True)

    assert renderer.render(context) == error  # No container.
    assert renderer.get_agent_input(context) == ""
    nodes.set(context.node_id, "container_id", str(inner))
    assert renderer.render(context) == error  # Wrong case and unrelated neighbors.
    assert renderer.get_agent_input(context) == ""
    nodes.set(first, "tags", "match")
    assert renderer.render(context) == valid
    assert renderer.get_agent_input(context) == f"External node:\nTag: match\nNode ID: {first}"
    nodes.connect(second, inner)
    assert renderer.render(context) == error  # Two distinct matches.
    assert renderer.get_agent_input(context) == ""
    nodes.disconnect(inner, first)
    assert renderer.render(context) == valid
    assert renderer.get_agent_input(context) == f"External node:\nTag: match\nNode ID: {second}"
    nodes.delete_property(second, "tags")
    assert renderer.render(context) == error
    assert renderer.get_agent_input(context) == ""


def test_external_node_agent_input_terminates_cycles_and_uses_current_target_type(context, user_type_packages):
    user_type_packages("custom", CUSTOM_TYPE)
    nodes = context.nodes
    first_container = nodes.create_node(type="container")
    second_container = nodes.create_node(type="container")
    first = context.node_id
    for key, value in {
        "type": "external_node", "container_id": str(first_container),
        "param": "second", "tags": "first", "note": "Ignored source note",
    }.items():
        nodes.set(first, key, value)
    second = nodes.create_node(
        type="external_node", container_id=str(second_container),
        param="first", tags="second", note="Delegated custom note",
    )
    nodes.connect(first_container, second)
    nodes.connect(first, second_container)
    renderer = resolve_node_type("external_node")
    header = f"External node:\nTag: second\nNode ID: {second}"

    assert renderer.get_agent_input(context) == (
        f"{header}\n\nExternal node:\nTag: first\nNode ID: {first}"
    )
    nodes.set(second, "type", "Custom")
    assert renderer.get_agent_input(context) == f"{header}\n\nDELEGATED CUSTOM NOTE"


def test_external_node_execution_never_uses_the_context(tmp_path):
    nodes = Mock(spec=Nodes)
    assert resolve_node_type("external_node").execute(NodeContext(1, tmp_path, nodes)) is None
    assert nodes.mock_calls == []


def test_copy_inherits_title_for_large_id_reported_present_by_nodes(tmp_path):
    target = 2**63
    properties = {
        1: {"type": "copy", "param": str(target)},
        target: {"type": "text", "title": "Large target"},
    }
    nodes = Mock(spec=Nodes, **{
        "node_exists.side_effect": properties.__contains__,
        "get_all.side_effect": properties.__getitem__,
    })

    assert resolve_node_type("copy").render(NodeContext(1, tmp_path, nodes)) == (
        NodeRender("Large target", "dashed")
    )


def test_copy_uses_first_nonempty_title_along_a_chain(context):
    nodes = context.nodes
    target = nodes.create_node(title="Final")
    middle = nodes.create_node(type="copy", param=str(target), title="Middle")
    nodes.set(context.node_id, "type", "copy")
    nodes.set(context.node_id, "param", str(middle))
    copy = resolve_node_type("copy")

    nodes.set(context.node_id, "title", "Own")
    assert copy.render(context) == NodeRender("Own", "dashed")
    nodes.delete_property(context.node_id, "title")
    assert copy.render(context) == NodeRender("Middle", "dashed")
    nodes.delete_property(middle, "title")
    assert copy.render(context) == NodeRender("Final", "dashed")


def test_copy_to_existing_target_without_properties_has_empty_title(context):
    target = context.nodes.create_node()
    context.nodes.set(context.node_id, "type", "copy")
    context.nodes.set(context.node_id, "param", str(target))

    assert resolve_node_type("copy").render(context) == NodeRender("", "dashed")


@pytest.mark.parametrize("param", [None, "", "not-an-id", "0", "-1", "2", str(2**63)],
                         ids=["absent", "empty", "text", "zero", "negative", "missing", "large"])
def test_copy_with_unusable_target_renders_its_own_title(context, param):
    nodes = context.nodes
    nodes.set(context.node_id, "type", "copy")
    nodes.set(context.node_id, "title", "Copy")
    if param is not None:
        nodes.set(context.node_id, "param", param)

    assert resolve_node_type("copy").render(context) == NodeRender("Copy", "dashed")


def test_copy_falls_back_when_decimal_conversion_fails(context):
    nodes = context.nodes
    nodes.set(context.node_id, "type", "copy")
    malformed = "9" * 641
    middle = nodes.create_node(type="copy", param=malformed, title="Inherited")
    nodes.set(context.node_id, "param", str(middle))

    previous_limit = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(640)
    try:
        assert resolve_node_type("copy").render(context) == NodeRender("Inherited", "dashed")
    finally:
        sys.set_int_max_str_digits(previous_limit)
    assert nodes.get(middle, "param") == malformed


def test_copy_stops_at_self_reference(context):
    nodes = context.nodes
    nodes.set(context.node_id, "type", "copy")
    nodes.set(context.node_id, "param", str(context.node_id))

    assert resolve_node_type("copy").render(context) == NodeRender("", "dashed")


def test_copy_stops_at_multi_node_cycle_with_best_available_title(context):
    nodes = context.nodes
    middle = nodes.create_node(type="copy", param=str(context.node_id), title="Middle")
    nodes.set(context.node_id, "type", "copy")
    nodes.set(context.node_id, "param", str(middle))

    assert resolve_node_type("copy").render(context) == NodeRender("Middle", "dashed")


def test_copy_rejects_missing_current_node(context):
    context.nodes.delete_node(context.node_id)
    with pytest.raises(NodePresentationError):
        resolve_node_type("copy").render(context)


def test_container_renders_double_border(context):
    nodes = context.nodes
    nodes.set(context.node_id, "type", "container")
    container = resolve_node_type("container")

    assert container.type == "container"
    assert container.render(context) == NodeRender(title="Container", border_style="double")
    assert nodes.get_all(context.node_id) == {"type": "container"}
    assert nodes.list_nodes() == [context.node_id]
    assert nodes.list_edges() == []


def test_container_executes_only_the_immediate_member_with_the_exact_tag(context, user_type_packages):
    user_type_packages("probe", f"""
        class Probe:
            type = "probe"

            def render(self, context):
                raise AssertionError("render called during execution")

            def get_agent_input(self, context):
                raise AssertionError("agent input called during execution")

            def execute(self, context):
                assert str(context.workspace_path) == {str(context.workspace_path)!r}
                note = context.nodes.get(context.node_id, "note", "")
                context.nodes.set(context.node_id, "note", note + "Executed")

        node_type = Probe()
    """)
    nodes = context.nodes
    container_id = str(context.node_id)
    nodes.set(context.node_id, "type", "container")
    member = nodes.create_node(type="probe", container_id=container_id, tags="execute", weight="-10")
    nested = nodes.create_node(type="container", container_id=container_id)
    nodes.create_node(type="probe", container_id=str(nested), tags="execute")
    outside = nodes.create_node(type="probe", tags="execute")
    nodes.connect(context.node_id, outside)
    for tags in ("Execute", "execute ", "execute,other"):
        nodes.create_node(type="probe", container_id=container_id, tags=tags, weight="100")

    assert resolve_node_type("container").execute(context) is None
    assert delegated_execution_node(nodes, context.node_id) == member
    assert nodes.get_many(nodes.list_nodes(), ["note"]) == {
        node_id: {"note": "Executed"} if node_id == member else {}
        for node_id in nodes.list_nodes()
    }


@pytest.mark.parametrize(("matches", "message"), [(0, "no"), (2, "multiple")])
def test_container_requires_one_immediate_execution_member(context, matches, message):
    nodes = context.nodes
    container_id = str(context.node_id)
    nodes.set(context.node_id, "type", "container")
    nested = nodes.create_node(type="container", container_id=container_id)
    nodes.create_node(type="link", container_id=str(nested), tags="execute")
    for _ in range(matches):
        nodes.create_node(type="link", container_id=container_id, tags="execute")

    with pytest.raises(ValueError, match=f"Container {container_id} has {message} immediate member.*'execute'"):
        resolve_node_type("container").execute(context)
    assert delegated_execution_node(nodes, context.node_id) is None


def test_delegated_execution_resolves_nested_containers_and_refuses_cycles(context):
    nodes = context.nodes
    root = context.node_id
    nodes.set(root, "type", "container")
    nested = nodes.create_node(type="container", container_id=str(root), tags="execute")
    worker = nodes.create_node(type="ai-runner", container_id=str(nested), tags="execute")

    assert delegated_execution_node(nodes, root) == worker
    assert delegated_execution_node(nodes, worker) is None

    nodes.delete_node(worker)
    nodes.set(root, "container_id", str(nested))
    nodes.set(root, "tags", "execute")
    assert delegated_execution_node(nodes, root) is None


def test_container_propagates_member_execution_errors(context, user_type_packages):
    user_type_packages("custom", CUSTOM_TYPE.replace("raise NotImplementedError", 'raise RuntimeError("delegated failure")'))
    context.nodes.set(context.node_id, "type", "container")
    context.nodes.create_node(type="Custom", container_id=str(context.node_id), tags="execute")

    with pytest.raises(RuntimeError, match="^delegated failure$"):
        resolve_node_type("container").execute(context)
