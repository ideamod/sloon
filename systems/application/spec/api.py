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
muted hollow circle for exited. The switcher opens in normal mode with
its search input hidden. Use j or Down to select the next worker and k
or Up to select the previous worker. Enter opens the selected worker
in the current window's Session pane and dismisses the modal on success.
Escape dismisses the modal. Ctrl+x immediately terminates the highlighted
worker through Sessions, including exited workers and legacy workers whose
workspace path is unknown. With no highlighted worker, Ctrl+x has no effect.

Slash enters search mode and shows and focuses the input with the
previously accepted query. Case-insensitively filter by title, workspace,
and container path as the user types, using the in-memory inventory.
Printable keys, including j and k, enter text. Up and Down can still move
through matching workers. Enter accepts the query
and returns to normal mode. Escape discards the edits, restores the
previous filter, and returns to normal mode. Both keys leave the modal
open. Ctrl+x cannot terminate a worker in search mode. When returning
to normal mode, hide the input and show the accepted filter if non-empty.
Accepting an empty query clears the filter. Preserve the highlighted
worker when it remains visible across filter changes. Show mode-specific
shortcut hints and keep keyboard input within the modal.

On successful termination, keep the modal open and refresh its read-only
inventory with the accepted filter intact. Highlight the entry at the
previous visible index or the last entry when the index is past the end.
Distinguish an empty inventory from a filter with no results. Report
attachment, termination, and refresh failures through the modal's error
message.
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
