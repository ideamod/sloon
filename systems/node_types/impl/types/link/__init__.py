"""Link node type implementation."""

from ....spec.api import NodeContext, NodeRender


class _LinkNodeType:
    type = "link"

    def render(self, context: NodeContext) -> NodeRender:
        return NodeRender(title=context.nodes.get(context.node_id, "title", ""), border_style="solid")

    def get_agent_input(self, context: NodeContext) -> str:
        properties = context.nodes.get_all(context.node_id)
        param = properties.get("param", "")
        note = properties.get("note", "")
        return "\n".join(filter(None, (param, note)))

    def execute(self, context: NodeContext) -> None:
        raise NotImplementedError


node_type = _LinkNodeType()

__all__ = ["node_type"]
