"""Interactive workspace composition.

The normal workspace command opens one Textual application with one event
loop. It borrows the workspace's SQLite connection and shares the Nodes and
Graph UI interfaces between Control and Visualization. Graph UI remains the
source of selection, layout, and active-container state.

The graph viewport fills the available area. Tab toggles a right sidebar in
normal mode. The sidebar starts hidden and contains the existing Control
status and selected-node details. Its visibility is transient and changes
only the viewport. The graph keeps its layout and reveals the selected node
if resizing clips it. Control bindings are active with either sidebar state.
Command and property inputs occupy a temporary bottom row. Title search
also shows its results there. Inputs retain existing editing, search,
submission, cancellation, clipboard, and external-editor behavior.

Local changes refresh the mounted graph in the same event-loop turn. At
100 ms intervals, check SQLite's connection change counters and refresh
after an external commit. On an unchanged database, skip graph projection,
placement, routing, and selected-node details. Sidebar visibility and
terminal resize reuse the existing graph snapshot. Sessions owns tmux
registration and terminal presentation. Neither sidebar state nor command
entry changes a worker or its viewer.
"""

from pathlib import Path
import sqlite3

from systems.graph_ui.spec.api import GraphUIAPI
from systems.nodes import Nodes


def main(nodes: Nodes, graph_ui: GraphUIAPI, workspace_path: Path,
         connection: sqlite3.Connection) -> None:
    """Open the interactive application until it exits."""
    ...
