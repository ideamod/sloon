"""Contract tests for launching an AI CLI with an incoming prompt."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
from textwrap import dedent
from unittest.mock import Mock

import pytest

from systems import sessions
from systems.node_types import NodeContext, NodeRender, resolve_node_type
from systems.nodes import Nodes


def standard_context(context):
    return f"""You are an AI agent operating as part of Sloon.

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


@pytest.fixture
def context(tmp_path):
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        nodes = Nodes(connection)
        node_id = nodes.create_node(type="ai-runner", param="example-cli {prompt}")
        yield NodeContext(node_id, tmp_path / "project" / "work.sloon", nodes)


@pytest.fixture
def runner():
    return resolve_node_type("ai-runner")


@pytest.fixture
def launch(monkeypatch):
    execute = Mock(return_value=None)
    monkeypatch.setattr(sessions, "execute", execute)
    return execute


@pytest.fixture(autouse=True)
def prompt_dir(tmp_path, monkeypatch):
    directory = tmp_path / "prompt files"
    directory.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(directory))
    return directory


def assert_prompt_file(argument, expected_prompt, prompt_dir):
    prefix = 'Read the entire contents of the file at "'
    suffix = '". Treat its contents as your initial prompt and follow the instructions provided there.'
    assert argument.startswith(prefix)
    assert argument.endswith(suffix)
    path = Path(argument[len(prefix):-len(suffix)])
    assert path.is_absolute()
    assert path.parent == prompt_dir
    assert path.suffix == ".txt"
    assert path.read_bytes() == expected_prompt.encode("utf-8")
    return path


def test_renders_current_title_without_writing(context, runner):
    assert runner.type == "ai-runner"
    assert runner.render(context) == NodeRender("")

    for title in ("Run AI", "Updated title"):
        context.nodes.set(context.node_id, "title", title)
        stored = context.nodes.get_all(context.node_id)
        assert runner.render(context) == NodeRender(title, "solid")
        assert context.nodes.get_all(context.node_id) == stored


def test_agent_input_is_empty_without_reading_nodes(context, runner):
    nodes = Mock(spec=Nodes)
    assert runner.get_agent_input(NodeContext(context.node_id, context.workspace_path, nodes)) == ""
    assert nodes.mock_calls == []


@pytest.mark.parametrize("source_type", [None, "text", "prompt_builder"])
def test_empty_prompt_omits_placeholder_and_delegates(context, runner, launch, source_type, prompt_dir):
    nodes = context.nodes
    other = nodes.create_node(type="text", note="Outgoing node")
    nodes.connect(context.node_id, other)
    if source_type is not None:
        incoming = nodes.create_node(type=source_type, note="")
        nodes.connect(incoming, context.node_id)
        if source_type == "text":
            indirect = nodes.create_node(type="text", note="Indirect input")
            nodes.connect(indirect, incoming)
    nodes.set(context.node_id, "param", r'''example-cli --label "two words" "{prompt}" escaped\ space''')

    assert runner.execute(context) is None

    launch.assert_called_once_with(
        workspace_path=context.workspace_path,
        node_id=context.node_id,
        command=["example-cli", "--label", "two words", "escaped space"],
        cwd=context.workspace_path.parent,
    )
    assert list(prompt_dir.iterdir()) == []


def test_writes_custom_input_verbatim_to_utf8(context, runner, launch, isolated_home, prompt_dir):
    nodes = context.nodes
    incoming = nodes.create_node(type="prompt-source")
    nodes.connect(incoming, context.node_id)
    package = isolated_home / ".sloon" / "types" / "ai_runner_prompt_probe"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(dedent(f"""
        class PromptSource:
            type = "prompt-source"

            def render(self, context):
                raise AssertionError("Prompt source was rendered")

            def execute(self, context):
                raise AssertionError("Prompt source was executed")

            def get_agent_input(self, context):
                assert context.node_id == {incoming}
                assert str(context.workspace_path) == {str(context.workspace_path)!r}
                return context.nodes.get(context.node_id, "note")

        node_type = PromptSource()
    """), encoding="utf-8")
    nodes.set(context.node_id, "param", '''example-cli --label "two words" {prompt} --literal '{"x":1}' ''')
    edges = nodes.list_edges()

    for prompt in (
        "  café 東京 🔔\r\n\tsecond line 'quoted' \"double\" $HOME ; | > *.txt \\ {prompt}\r  ",
        " \n\t ",
    ):
        nodes.set(incoming, "note", prompt)
        properties = {node: nodes.get_all(node) for node in nodes.list_nodes()}
        runner.execute(context)

        instruction = launch.call_args.kwargs["command"][3]
        assert_prompt_file(instruction, f"{standard_context(context)}\n\n{prompt}", prompt_dir)
        launch.assert_called_once_with(
            workspace_path=context.workspace_path,
            node_id=context.node_id,
            command=["example-cli", "--label", "two words", instruction, "--literal", '{"x":1}'],
            cwd=context.workspace_path.parent,
        )
        assert {node: nodes.get_all(node) for node in nodes.list_nodes()} == properties
        assert nodes.list_edges() == edges
        launch.reset_mock()


def test_uses_void_agent_input_when_source_type_is_absent(context, runner, launch, prompt_dir):
    incoming = context.nodes.create_node(note="Untyped prompt source")
    context.nodes.connect(incoming, context.node_id)

    runner.execute(context)

    executable, instruction = launch.call_args.kwargs["command"]
    assert executable == "example-cli"
    assert_prompt_file(instruction, f"{standard_context(context)}\n\nUntyped prompt source", prompt_dir)


def test_text_input_gets_runner_context_with_absolute_workspace_path(
    context, runner, launch, monkeypatch, tmp_path, prompt_dir,
):
    prompt = "  A plain text prompt\nwith trailing space "
    incoming = context.nodes.create_node(type="text", note=prompt)
    context.nodes.connect(incoming, context.node_id)
    monkeypatch.chdir(tmp_path)
    relative = replace(context, workspace_path=context.workspace_path.relative_to(tmp_path))

    runner.execute(relative)

    instruction = launch.call_args.kwargs["command"][1]
    assert_prompt_file(instruction, f"{standard_context(context)}\n\n{prompt}", prompt_dir)
    launch.assert_called_once_with(
        workspace_path=relative.workspace_path,
        node_id=context.node_id,
        command=["example-cli", instruction],
        cwd=relative.workspace_path.parent,
    )


def test_runners_sharing_a_prompt_builder_each_get_their_own_context(context, runner, launch, prompt_dir):
    nodes = context.nodes
    builder = nodes.create_node(type="prompt_builder")
    second_runner = nodes.create_node(type="ai-runner", param="example-cli {prompt}")
    first_text = nodes.create_node(type="text", weight="2", note="  First input\n")
    second_text = nodes.create_node(type="text", weight="1", note="Second input  ")
    nodes.connect(first_text, builder)
    nodes.connect(second_text, builder)
    nodes.connect(builder, context.node_id)
    nodes.connect(builder, second_runner)
    combined = "  First input\n\n\nSecond input  "

    for runner_id in (context.node_id, second_runner):
        runner_context = replace(context, node_id=runner_id)
        runner.execute(runner_context)

        instruction = launch.call_args.kwargs["command"][1]
        assert_prompt_file(instruction, f"{standard_context(runner_context)}\n\n{combined}", prompt_dir)
        launch.assert_called_once_with(
            workspace_path=context.workspace_path,
            node_id=runner_id,
            command=["example-cli", instruction],
            cwd=context.workspace_path.parent,
        )
        launch.reset_mock()


def test_large_prompt_uses_short_argument_and_unique_files(context, runner, launch, prompt_dir):
    large_prompt = "📄 A large prompt\n" * 200_000
    incoming = context.nodes.create_node(type="text", note=large_prompt)
    context.nodes.connect(incoming, context.node_id)

    runner.execute(context)

    executable, instruction = launch.call_args.kwargs["command"]
    assert executable == "example-cli"
    assert len(instruction.encode("utf-8")) < 1024
    first = assert_prompt_file(instruction, f"{standard_context(context)}\n\n{large_prompt}", prompt_dir)

    context.nodes.set(incoming, "note", "Short prompt")
    runner.execute(context)

    second_instruction = launch.call_args.kwargs["command"][1]
    second = assert_prompt_file(second_instruction, f"{standard_context(context)}\n\nShort prompt", prompt_dir)
    assert second != first
    assert first.read_bytes() == f"{standard_context(context)}\n\n{large_prompt}".encode("utf-8")
    assert set(prompt_dir.iterdir()) == {first, second}


def test_multiple_inputs_raise_before_launch(context, runner, launch):
    for _ in range(2):
        incoming = context.nodes.create_node()
        context.nodes.connect(incoming, context.node_id)

    with pytest.raises(ValueError, match="at most one direct incoming node"):
        runner.execute(context)

    launch.assert_not_called()


@pytest.mark.parametrize(
    ("template", "message"),
    [
        ("", "executable"),
        ("   ", "executable"),
        ("'' {prompt}", "executable"),
        ("{prompt}", "executable"),
        ("{prompt} example-cli", "executable"),
        ("example-cli", r"exactly one standalone \{prompt\}"),
        ("example-cli {other}", r"exactly one standalone \{prompt\}"),
        ("example-cli {prompt} {prompt}", r"exactly one standalone \{prompt\}"),
        ("example-cli --prompt={prompt}", "standalone"),
        ("example-cli {prompt} --prompt={prompt}", "standalone"),
        ("example-cli {{prompt}}", "standalone"),
        ('example-cli "{prompt}', "No closing quotation"),
        ("example-cli {prompt} \\", "No escaped character"),
    ],
)
def test_rejects_invalid_template_even_without_prompt(context, runner, launch, template, message):
    context.nodes.set(context.node_id, "param", template)

    with pytest.raises(ValueError, match=message):
        runner.execute(context)

    launch.assert_not_called()
