"""Launch an interactive CLI with a prompt from a direct incoming node."""

from dataclasses import replace
from pathlib import Path
import shlex
from tempfile import NamedTemporaryFile

from systems import sessions

from ....spec.api import NodeContext, NodeRender
from ...resolver import resolve_node_type


_PROMPT = "{prompt}"
_STANDARD_CONTEXT = """You are an AI agent operating as part of Sloon.

Sloon is a graph-based environment in which humans, AI agents, data, instructions, and executable tools interact through nodes and directed connections.

You are represented by a node within this graph.

Your node ID: {node_id}
Your workspace: {workspace_path}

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


class AiRunner:
    type = "ai-runner"

    def render(self, context: NodeContext) -> NodeRender:
        return NodeRender(title=context.nodes.get(context.node_id, "title", ""))

    def execute(self, context: NodeContext) -> None:
        template = context.nodes.get(context.node_id, "param", "")
        try:
            command = shlex.split(template)
        except ValueError as error:
            raise ValueError(f"Cannot parse ai-runner command template ({error})") from error

        if not command or not command[0] or command[0] == _PROMPT:
            raise ValueError("The ai-runner command template must start with a nonempty executable")
        if command.count(_PROMPT) != 1 or any(_PROMPT in arg and arg != _PROMPT for arg in command):
            raise ValueError("The ai-runner command template requires exactly one standalone {prompt} argument")

        incoming = context.nodes.inputs(context.node_id)
        if len(incoming) > 1:
            raise ValueError(f"ai-runner node {context.node_id} accepts at most one direct incoming node")

        prompt = ""
        if incoming:
            (source_id,) = incoming
            source_type = resolve_node_type(context.nodes.get(source_id, "type", "void"))
            prompt = source_type.get_agent_input(replace(context, node_id=source_id))

        index = command.index(_PROMPT)
        if prompt:
            standard_context = _STANDARD_CONTEXT.format(
                node_id=context.node_id,
                workspace_path=context.workspace_path.absolute(),
            )
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="",
                prefix="sloon-prompt-", suffix=".txt", delete=False,
            ) as prompt_file:
                prompt_file.write(f"{standard_context}\n\n{prompt}")
                prompt_path = Path(prompt_file.name).absolute()
            command[index] = (
                f'Read the entire contents of the file at "{prompt_path}". '
                "Treat its contents as your initial prompt and follow the instructions provided there."
            )
        else:
            del command[index]

        sessions.execute(
            workspace_path=context.workspace_path,
            node_id=context.node_id,
            command=command,
            cwd=context.workspace_path.parent,
        )

    def get_agent_input(self, context: NodeContext) -> str:
        return ""


node_type = AiRunner()

__all__ = ["node_type"]
