"""Read-only presentation and agent input for a container neighbor reference."""

from dataclasses import replace

from ...resolver import resolve_node_type
from ....spec.api import NodeContext, NodeRender


def _container_node_id(value: str) -> int | None:
    if not value.isascii() or not value.isdecimal() or value.startswith("0"):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _resolve_reference(context: NodeContext) -> tuple[str, int | None]:
    nodes = context.nodes
    properties = nodes.get_all(context.node_id)
    tag = properties.get("param", "")
    container = _container_node_id(properties.get("container_id", ""))
    if (
        container is None
        or not nodes.node_exists(container)
        or nodes.get(container, "type", "") != "container"
    ):
        return tag, None

    neighbors = sorted(set(nodes.inputs(container)) | set(nodes.outputs(container)))
    matches = [
        node_id for node_id, values in nodes.get_many(neighbors, ["tags"]).items()
        if values.get("tags") == tag
    ]
    return tag, matches[0] if len(matches) == 1 else None


class _ExternalNodeType:
    type = "external_node"

    def render(self, context: NodeContext) -> NodeRender:
        tag, target = _resolve_reference(context)
        return NodeRender(
            title=f"tag:{tag}",
            border_style="tilde" if target is not None else "tilde_error",
            override_title=True,
        )

    def get_agent_input(self, context: NodeContext) -> str:
        visited: set[int] = set()
        sections: list[str] = []
        current = context
        while current.node_id not in visited:
            visited.add(current.node_id)
            tag, target = _resolve_reference(current)
            if target is None:
                break

            sections.append(f"External node:\nTag: {tag}\nNode ID: {target}")
            target_type = resolve_node_type(context.nodes.get(target, "type", "void"))
            current = replace(context, node_id=target)
            # Walk built-in references in this loop so even long chains use no recursion.
            if target_type is not self:
                content = target_type.get_agent_input(current)
                if content:
                    sections.append(content)
                break
        return "\n\n".join(sections)

    def execute(self, context: NodeContext) -> None:
        return None


node_type = _ExternalNodeType()

__all__ = ["node_type"]
