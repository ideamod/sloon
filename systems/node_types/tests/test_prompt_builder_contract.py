"""Contract tests for constructing Sloon prompts."""

from contextlib import closing
import sqlite3
from textwrap import dedent

import pytest

from systems.node_types import NodeContext, NodeRender, resolve_node_type
from systems.nodes import Nodes


@pytest.fixture
def context(tmp_path):
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        nodes = Nodes(connection)
        node_id = nodes.create_node(note="The prompt target's own note")
        yield NodeContext(node_id, tmp_path / "work.sloon", nodes)


@pytest.fixture
def prompt_builder():
    return resolve_node_type("prompt_builder")


def test_prompt_builder_uses_standard_rendering_and_executes_as_a_noop(context, prompt_builder):
    nodes = context.nodes
    nodes.set(context.node_id, "title", "Build a prompt")
    stored = nodes.get_all(context.node_id)

    assert prompt_builder.type == "prompt_builder"
    assert prompt_builder.render(context) == NodeRender("Build a prompt")
    assert prompt_builder.execute(context) is None
    assert nodes.get_all(context.node_id) == stored
    assert nodes.list_nodes() == [context.node_id]
    assert nodes.list_edges() == []


@pytest.mark.parametrize("with_empty_inputs", [False, True])
def test_prompt_is_empty_when_no_input_contributes_content(context, prompt_builder, with_empty_inputs):
    if with_empty_inputs:
        empty_text = context.nodes.create_node(type="text", note="")
        empty_copy = context.nodes.create_node(type="copy", note="Ignored")
        context.nodes.connect(empty_text, context.node_id)
        context.nodes.connect(empty_copy, context.node_id)

    assert prompt_builder.get_agent_input(context) == ""


def test_prompt_combines_only_direct_nonempty_input_in_weight_and_id_order(context, prompt_builder):
    nodes = context.nodes
    peer = nodes.create_node(note="default weight", h_weight="100")
    invalid = nodes.create_node(type="text", weight="invalid", note="  invalid weight\n")
    negative = nodes.create_node(type="text", weight="-2", note="negative weight")
    first = nodes.create_node(type="file", weight=" +1_0 ", param="path", note="file note")
    tied = nodes.create_node(type="text", weight="10", note="tied weight")
    empty = nodes.create_node(type="copy", weight="1000", note="No agent input")
    indirect = nodes.create_node(note="Indirect input")
    output = nodes.create_node(note="Outgoing only")
    for node in (tied, first, empty, negative, invalid, peer):
        nodes.connect(node, context.node_id)
    nodes.connect(indirect, tied)
    nodes.connect(context.node_id, output)
    edges = nodes.list_edges()
    properties = {node: nodes.get_all(node) for node in nodes.list_nodes()}

    text = prompt_builder.get_agent_input(context)

    assert text == (
        "path\nfile note\n\ntied weight\n\ndefault weight\n\n"
        "  invalid weight\n\n\nnegative weight"
    )
    assert nodes.list_edges() == edges
    assert {node: nodes.get_all(node) for node in nodes.list_nodes()} == properties


def test_delegates_with_input_node_context_without_rendering_or_executing(context, prompt_builder, isolated_home):
    nodes = context.nodes
    custom = nodes.create_node(type="custom", note="  delegated body ")
    nodes.connect(custom, context.node_id)
    package = isolated_home / ".sloon" / "types" / "prompt_probe"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(dedent(f"""
        class Custom:
            type = "custom"

            def render(self, context):
                raise AssertionError("Prompt Builder attempted to render")

            def execute(self, context):
                raise AssertionError("Prompt Builder attempted to execute")

            def get_agent_input(self, context):
                assert context.node_id == {custom}
                assert str(context.workspace_path) == {str(context.workspace_path)!r}
                return context.nodes.get(context.node_id, "note")

        node_type = Custom()
    """), encoding="utf-8")

    assert prompt_builder.get_agent_input(context) == "  delegated body "

