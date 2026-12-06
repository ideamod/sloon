"""Container presentation and execution through a tagged member."""

from dataclasses import replace

from systems.nodes import NodeNotFoundError, Nodes

from ....spec.api import NodeContext, NodeRender
from ...resolver import resolve_node_type


def _execution_members(properties: dict[int, dict[str, str]], container_id: int) -> list[int]:
    membership = str(container_id)
    return [
        node_id for node_id, values in properties.items()
        if values.get("container_id") == membership and values.get("tags") == "execute"
    ]


def delegated_execution_node(nodes: Nodes, node_id: int) -> int | None:
    try:
        if nodes.get(node_id, "type", "void") != _ContainerNodeType.type:
            return None
    except NodeNotFoundError:
        return None

    with nodes.transaction():
        properties = nodes.get_many(nodes.list_nodes(), ["container_id", "tags", "type"])

    current = node_id
    visited: set[int] = set()
    while properties.get(current, {}).get("type") == _ContainerNodeType.type:
        if current in visited:
            return None
        visited.add(current)
        matches = _execution_members(properties, current)
        if len(matches) != 1:
            return None
        current = matches[0]
    return current if current != node_id else None


class _ContainerNodeType:
    type = "container"

    def render(self, context: NodeContext) -> NodeRender:
        return NodeRender(title="Container", border_style="double")

    def get_agent_input(self, context: NodeContext) -> str:
        return ""

    def execute(self, context: NodeContext) -> None:
        nodes = context.nodes
        container_id = context.node_id
        properties = nodes.get_many(nodes.list_nodes(), ["container_id", "tags", "type"])
        matches = _execution_members(properties, container_id)
        if not matches:
            raise ValueError(f"Container {container_id} has no immediate member tagged 'execute'")
        if len(matches) > 1:
            raise ValueError(f"Container {container_id} has multiple immediate members tagged 'execute'")

        member = matches[0]
        node_type = resolve_node_type(properties[member].get("type", "void"))
        node_type.execute(replace(context, node_id=member))


node_type = _ContainerNodeType()

__all__ = ["node_type"]
