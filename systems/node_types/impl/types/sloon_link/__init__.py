"""Open a workspace in a tab of the current application."""

from systems.node_types.spec.api import NodeContext, NodeRender

from ...workspace_link import read_workspace_link


class SloonLink:
    type = "sloon-link"

    def render(self, context: NodeContext) -> NodeRender:
        return NodeRender(title=context.nodes.get(context.node_id, "title", ""),
                          border_style="dashed")

    def get_agent_input(self, context: NodeContext) -> str:
        return ""

    def execute(self, context: NodeContext) -> None:
        if context.open_workspace_tab is None:
            raise RuntimeError("sloon-link requires an application that supports workspace tabs")
        _, path = read_workspace_link(context)
        context.open_workspace_tab(path)


node_type = SloonLink()
