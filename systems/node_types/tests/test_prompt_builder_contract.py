"""Contract tests for constructing Sloon prompts."""

from contextlib import closing
from dataclasses import replace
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


def test_prompt_with_no_inputs_is_the_exact_standard_context(context, prompt_builder, monkeypatch):
    monkeypatch.chdir(context.workspace_path.parent)
    relative = replace(context, workspace_path=context.workspace_path.relative_to(context.workspace_path.parent))
    assert prompt_builder.get_agent_input(relative) == f"""You are an AI agent operating as part of Sloon.

Sloon is a graph-based environment in which humans, AI agents, data, instructions, and executable tools interact through nodes and directed connections.

You are represented by a node within this graph.

Your node ID: {context.node_id}
Your workspace: {context.workspace_path}

### Graph structure

Nodes can be organized into containers. A container encapsulates an internal graph while remaining a node in its parent graph.

You may operate inside a container.

### Internal and external inputs

Your incoming nodes provide the information, instructions, and context necessary to perform your task.

Internal inputs are nodes connected directly to your node within the same graph.

External inputs are provided through `external_node` nodes, which reference nodes outside your container.

An `external_node` uses its `param` property to specify an expected tag. It references the unique node with that tag among the immediate container's direct neighbors, regardless of connection direction.

External references can provide information or identify nodes that need to be updated as part of your task.

Tags are arbitrary identifiers and have no predefined semantics.

### Interaction with Sloon

You can interact with the graph through the Sloon CLI.

Before performing your task, run:

`sloon skill readwrite`

Read the returned instructions and follow them when interacting with Sloon.

Use the workspace specified above.

Treat the graph as your working environment. Perform the requested actions within this environment rather than merely describing what should be done.

Respect the existing graph structure and container boundaries. Avoid modifying unrelated nodes or connections."""


def test_prompt_appends_only_direct_nonempty_input_in_weight_and_id_order(context, prompt_builder):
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

    assert text.endswith(
        "Avoid modifying unrelated nodes or connections.\n\n"
        "path\nfile note\n\ntied weight\n\ndefault weight\n\n"
        "  invalid weight\n\n\nnegative weight"
    )
    for excluded in ("Indirect input", "Outgoing only", "No agent input", "prompt target's own note"):
        assert excluded not in text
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

    assert prompt_builder.get_agent_input(context).endswith("\n\n  delegated body ")

