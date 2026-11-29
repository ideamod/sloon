"""Container presentation and execution through a tagged member."""

from dataclasses import replace

from ....spec.api import NodeContext, NodeRender
from ...resolver import resolve_node_type


class _ContainerNodeType:
    type = "container"

    def render(self, context: NodeContext) -> NodeRender:
        return NodeRender(title="Container", border_style="double")

    def get_agent_input(self, context: NodeContext) -> str:
        return ""

    def execute(self, context: NodeContext) -> None:
        nodes = context.nodes
        container_id = str(context.node_id)
        properties = nodes.get_many(nodes.list_nodes(), ["container_id", "tags", "type"])
        matches = [
            node_id for node_id, values in properties.items()
            if values.get("container_id") == container_id and values.get("tags") == "execute"
        ]
        if not matches:
            raise ValueError(f"Container {container_id} has no immediate member tagged 'execute'")
        if len(matches) > 1:
            raise ValueError(f"Container {container_id} has multiple immediate members tagged 'execute'")

        member = matches[0]
        node_type = resolve_node_type(properties[member].get("type", "void"))
        node_type.execute(replace(context, node_id=member))


node_type = _ContainerNodeType()

__all__ = ["node_type"]
