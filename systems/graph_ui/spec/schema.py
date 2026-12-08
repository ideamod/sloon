"""Persistent graph UI schema.

SQLite table:
- graph_ui_params
    - parameter TEXT PRIMARY KEY
    - value INTEGER NOT NULL

- graph_ui_collapsed_nodes
    - node_id INTEGER PRIMARY KEY

- graph_ui_container_layouts
    - container_id BLOB NOT NULL PRIMARY KEY
    - layout_id TEXT NOT NULL, constrained to "mind-map" or "free"

- graph_ui_column_widths
    - container_id BLOB NOT NULL
    - layout_id TEXT NOT NULL, constrained to "mind-map" or "free"
    - column_key TEXT NOT NULL, canonical decimal logical column
    - width INTEGER NOT NULL, at least 3
    - PRIMARY KEY (container_id, layout_id, column_key)

Parameters:
- SELECTED_NODE stores the currently selected node ID.
- ACTIVE_CONTAINER_ID stores the exact UTF-8 bytes of the active container ID
  as a SQLite BLOB to preserve text under the existing integer affinity.
  An absent parameter or an empty string represents the root graph.
- NODE_WIDTH stores the global main-node width. If absent, the public API
  returns the existing default of 12.
- NODE_HEIGHT stores the global number of interior node text rows. If absent,
  the public API returns the default of 1.
- SHOW_NODE_IDS stores global node-ID visibility as 1 or 0. If absent, the
  public API returns the default of True.

The NODE_HEIGHT value follows the same persistence model as NODE_WIDTH: it is
stored as an integer row in graph_ui_params, survives reopening the API, and is
committed by its setter. An absent parameter has its documented default.

SHOW_NODE_IDS follows the same persistence model. It is owned by Graph UI;
Visualization reads it and Control changes it through the public Graph UI API.

Each row in graph_ui_collapsed_nodes represents one collapsed node ID. The
table is an independent persisted set: there is deliberately no foreign key to
Graph, so temporarily hidden or deleted nodes retain their UI state. An absent
row means expanded. Repeating an insert or delete is idempotent.

Each row in graph_ui_container_layouts stores an explicit layout selection.
The key is the exact UTF-8 bytes of the textual container ID, with an empty
key for the root graph. An absent row or table defaults to "mind-map". Each
container is looked up independently. The first layout write creates the
table and persists the setting in one transaction.

Each row in graph_ui_column_widths overrides one column in the exact workspace
root or container and layout. The container key is encoded as for layout
settings. There is no inheritance. An absent row uses NODE_WIDTH and rows
remain available if their column is temporarily empty. Legacy workspaces
with no width table have no overrides. The first override creates the table
and setting in one transaction.

Graph UI tables are independent of the graph's node table and its lifecycle.
"""
