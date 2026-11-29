"""Read-only presentation for a reference to a container neighbor."""

from ....spec.api import NodeContext, NodeRender


def _container_node_id(value: str) -> int | None:
    if not value.isascii() or not value.isdecimal() or value.startswith("0"):
        return None
    try:
        return int(value)
    except ValueError:
        return None


class _ExternalNodeType:
    type = "external_node"

    def render(self, context: NodeContext) -> NodeRender:
        nodes = context.nodes
        properties = nodes.get_all(context.node_id)
        tag = properties.get("param", "")
        container = _container_node_id(properties.get("container_id", ""))
        matches = 0
        if (
            container is not None
            and nodes.node_exists(container)
            and nodes.get(container, "type", "") == "container"
        ):
            neighbors = sorted(set(nodes.inputs(container)) | set(nodes.outputs(container)))
            matches = sum(
                values.get("tags") == tag
                for values in nodes.get_many(neighbors, ["tags"]).values()
            )

        return NodeRender(
            title=f"tag:{tag}",
            border_style="tilde" if matches == 1 else "tilde_error",
            override_title=True,
        )

    def get_agent_input(self, context: NodeContext) -> str:
        return ""

    def execute(self, context: NodeContext) -> None:
        return None


node_type = _ExternalNodeType()

__all__ = ["node_type"]
