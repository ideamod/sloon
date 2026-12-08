"""Open or reuse a Sloon workspace in tmux."""

from pathlib import Path

from systems import sessions
from systems.node_types.spec.api import NodeContext, NodeRender

from ...workspace_link import read_workspace_link


SLOON_COMMAND = (str(Path(__file__).resolve().parents[5] / "sloon"),)


class SloonLinkTmux:
    type = "sloon-link-tmux"

    def render(self, context: NodeContext) -> NodeRender:
        return NodeRender(title=context.nodes.get(context.node_id, "title", ""),
                          border_style="dashed")

    def get_agent_input(self, context: NodeContext) -> str:
        return ""

    def execute(self, context: NodeContext) -> None:
        raw, path = read_workspace_link(context, require_absolute=True)
        prefix = (*SLOON_COMMAND, "--workspace", str(path.resolve(strict=True)))
        sessions.open_workspace(raw, (*prefix, "app"))


node_type = SloonLinkTmux()
