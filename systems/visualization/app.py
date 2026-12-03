"""Application startup for the terminal graph viewer."""

from pathlib import Path

from systems.graph_ui.spec.api import GraphUIAPI
from systems.nodes import Nodes
from systems.node_types import resolve_node_type
from systems.visualization import open_visualization


def main(nodes_api: Nodes, graph_ui: GraphUIAPI, workspace_path: Path) -> None:
    open_visualization(
        nodes_api,
        graph_ui,
        resolve_node_type,
        workspace_path=workspace_path,
    ).run()
