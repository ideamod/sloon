"""Construct a Sloon prompt from a node's direct incoming inputs."""

from dataclasses import replace

from ....spec.api import NodeContext, NodeRender
from ...resolver import resolve_node_type


def _weight(value: str) -> int:
    if not isinstance(value, str):
        return 0
    try:
        return int(value)
    except ValueError:
        return 0


class _PromptBuilderNodeType:
    type = "prompt_builder"

    def render(self, context: NodeContext) -> NodeRender:
        return NodeRender(title=context.nodes.get(context.node_id, "title", ""))

    def execute(self, context: NodeContext) -> None:
        return None

    def get_agent_input(self, context: NodeContext) -> str:
        sections = [f"""You are an AI agent operating as part of Sloon.

Sloon is a graph-based environment in which humans, AI agents, data, instructions, and executable tools interact through nodes and directed connections.

You are represented by a node within this graph.

Your node ID: {context.node_id}
Your workspace: {context.workspace_path.absolute()}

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

Respect the existing graph structure and container boundaries. Avoid modifying unrelated nodes or connections."""]

        incoming = context.nodes.inputs(context.node_id)
        properties = context.nodes.get_many(incoming, ["weight", "type"])
        ordered_inputs = sorted(
            incoming,
            key=lambda node_id: (-_weight(properties[node_id].get("weight", "0")), node_id),
        )
        for node_id in ordered_inputs:
            node_type = resolve_node_type(properties[node_id].get("type", "void"))
            content = node_type.get_agent_input(replace(context, node_id=node_id))
            if content:
                sections.append(content)
        return "\n\n".join(sections)


node_type = _PromptBuilderNodeType()

__all__ = ["node_type"]
