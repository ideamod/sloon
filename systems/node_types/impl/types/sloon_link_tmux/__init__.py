"""Open or reuse a Sloon workspace in tmux."""

from pathlib import Path

from systems import sessions
from systems.node_types.spec.api import NodeContext, NodeRender


SLOON_COMMAND = (str(Path(__file__).resolve().parents[5] / "sloon"),)


class SloonLinkTmux:
    type = "sloon-link-tmux"

    def render(self, context: NodeContext) -> NodeRender:
        return NodeRender(title=context.nodes.get(context.node_id, "title", ""),
                          border_style="dashed")

    def get_agent_input(self, context: NodeContext) -> str:
        return ""

    def execute(self, context: NodeContext) -> None:
        raw = context.nodes.get(context.node_id, "param", "").strip()
        if not raw:
            raise ValueError("param must contain a .sloon path")
        path = Path(raw).expanduser()
        if not path.is_absolute() or path.suffix != ".sloon":
            raise ValueError("param must be an absolute .sloon path")
        prefix = (*SLOON_COMMAND, "--workspace", str(path.resolve(strict=True)))
        sessions.open_workspace(raw, (*prefix, "visualize"), (*prefix, "control"))


node_type = SloonLinkTmux()
