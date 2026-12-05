"""Link node type implementation."""

import subprocess
from threading import Thread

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
        param = context.nodes.get(context.node_id, "param", "")
        if not param:
            return

        process = subprocess.Popen(
            ["open", "--", param],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        Thread(target=process.wait, daemon=True).start()


node_type = _LinkNodeType()

__all__ = ["node_type"]
