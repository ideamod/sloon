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

Press ``s`` in normal navigation mode to open a modal session switcher
with either sidebar state. Take one read-only inventory of workers on the
current tmux server. Resolve each actual worker node's title and container
ancestry from its own workspace using read-only storage. Use the best
available workspace and node identity when metadata is missing, invalid,
or inaccessible. Reuse workspace connections and ancestor reads within
the inventory. Do not change workspace databases to retrieve metadata.

Show the workspace name, node title, optional root-to-leaf container path,
and running or exited state. Use a green filled circle for running and a
muted hollow circle for exited. Case-insensitively filter by title,
workspace, and container path using the in-memory inventory. Up and Down
move the selection, Enter opens the selected worker, and Escape dismisses
the modal. Distinguish an empty inventory from a filter with no results.
The modal owns its input, including keys normally bound to graph actions.

Open the existing worker in the current window's Session pane through
Sessions and dismiss the modal on success. Ctrl+x immediately terminates
the highlighted worker through Sessions, including exited workers and
legacy workers whose workspace path is unknown. Show Ctrl+x Kill in
the shortcut hints. With no highlighted worker, Ctrl+x has no effect.

On successful termination, keep the modal open and refresh its read-only
inventory with the current search text and cursor intact. Highlight the
entry at the previous visible index or the last entry when the index
is past the end. Use the existing empty states. Report attachment,
termination, and refresh failures through the modal's error message.
Preserve keyboard focus in Sloon, current workspace, active container,
graph selection, graph data, and sidebar visibility. Collect fresh session
information on opening the modal and after successful termination.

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
