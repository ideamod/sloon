"""Combine agent input from a node's direct incoming nodes."""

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
        sections = []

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
