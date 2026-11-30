import shlex

from systems import sessions
from systems.node_types.spec.api import NodeContext, NodeRender


class CmdSession:
    type = "cmd-session"

    def render(self, context: NodeContext) -> NodeRender:
        return NodeRender(
            title=context.nodes.get(context.node_id, "title", ""),
            border_style="solid",
        )

    def execute(self, context: NodeContext) -> None:
        param = context.nodes.get(context.node_id, "param", "")
        try:
            command = shlex.split(param)
        except ValueError as error:
            raise ValueError(f"Cannot parse cmd-session command ({error})") from error

        if not command or not command[0]:
            raise ValueError("Empty cmd-session command")

        sessions.execute(
            workspace_path=context.workspace_path,
            node_id=context.node_id,
            command=command,
            cwd=context.workspace_path.parent,
        )

    def get_agent_input(self, context: NodeContext) -> str:
        return ""


node_type = CmdSession()

__all__ = ["node_type"]
