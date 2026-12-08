"""Public API contract for shared graph presentation and view navigation."""

from __future__ import annotations

import sqlite3
from typing import Protocol


class GraphUIAPI(Protocol):
    """Public interface for graph UI state."""

    def get_selected_node(self) -> int | None:
        """Return the selected node ID, or None if none has been selected."""
        ...

    def select_node(self, node_id: int | None) -> None:
        """Select node_id, replacing the previous selection.

        Pass None to clear the selection. The node does not need to exist.
        Persistent navigation commits before returning unless the caller supplied
        an active transaction. A transient view writes only to memory.
        """
        ...

    def get_active_container_id(self) -> str:
        """Return the textual active container ID, defaulting to root ("")."""
        ...

    def set_active_container_id(self, container_id: str) -> None:
        """Store the exact textual container ID, using "" for root.

        Reject non-strings and strings that cannot be UTF-8 encoded with
        ValueError. Graph UI does not check whether the container exists.
        Persistent navigation joins an active transaction or commits before
        returning. A transient view writes only to memory.
        """
        ...

    def get_container_layout(self, container_id: str) -> str:
        """Return the layout selected for the exact textual container ID.

        Use "" for the root graph. A container without an explicit setting
        returns "mind-map" regardless of the active container or any parent's
        setting. If the layout settings table is absent, return the same
        default. Reading does not change the schema or records.

        Reject non-strings and strings that cannot be UTF-8 encoded with
        ValueError. Graph UI does not check whether the container exists.
        """
        ...

    def set_container_layout(self, container_id: str, layout_id: str) -> None:
        """Persist "mind-map" or "free" for the specified container or root.

        Use the same container ID rules as get_container_layout. Raise
        ValueError for unsupported layout IDs or invalid container IDs and
        leave state unchanged. This changes only the specified container's
        layout setting. Create the layout table if needed in the same
        transaction as the setting. Join an active transaction or commit
        before returning.
        """
        ...

    def get_node_width(self) -> int:
        """Return the persisted node width, defaulting to 12."""
        ...

    def set_node_width(self, width: int) -> None:
        """Persist a node width of at least three terminal cells.

        Raise ValueError for invalid widths. The change is committed before
        the method returns unless the caller supplied an active transaction.
        """
        ...

    def get_column_widths(self, container_id: str, layout_id: str) -> dict[int, int]:
        """Return a copy of the custom widths for the exact container and layout.

        Use "" for root and "mind-map" or "free" for layout. Mind Map uses
        global logical column indices and Free Layout uses signed free_x
        coordinates. A missing table or scope returns an empty dictionary
        without modifying the workspace. Settings are shared by all views
        backed by the same workspace database.
        """
        ...

    def set_column_width(
        self, container_id: str, layout_id: str, column: int, width: int | None,
    ) -> None:
        """Set a custom width of at least three cells, or remove it with None.

        Use the same scope as get_column_widths. Reject invalid scope,
        non-integer columns, and invalid widths with ValueError. Affect only
        the specified column and leave the workspace default intact. Join
        an active transaction or commit before returning.
        """
        ...

    def get_node_height(self) -> int:
        """Return the persisted number of interior node text rows.

        Return 1 when no node height has been persisted.
        """
        ...

    def set_node_height(self, height: int) -> None:
        """Persist a global node text height of at least one row.

        ``height`` is the exact number of interior text rows in every node.
        Raise ValueError for values that are not integers of at least 1,
        without changing the current value. The change is committed before
        the method returns unless the caller supplied an active transaction.
        """
        ...

    def get_show_node_ids(self) -> bool:
        """Return whether Visualization should display node IDs.

        Return True when no value has been persisted.
        """
        ...

    def set_show_node_ids(self, show: bool) -> None:
        """Persist global node-ID visibility.

        ``show`` must be a bool. Raise ValueError without changing the current
        value for any other input. The change is committed before returning
        unless the caller supplied an active transaction.
        """
        ...

    def get_collapsed_node_ids(self) -> set[int]:
        """Return a defensive copy of all persisted collapsed node IDs.

        Return an empty set when no nodes have been collapsed. IDs are UI
        state and do not need to identify nodes currently present in Graph.
        Reading does not create or modify records.
        """
        ...

    def set_node_collapsed(self, node_id: int, collapsed: bool) -> None:
        """Persist whether ``node_id`` is collapsed.

        ``node_id`` must be an integer, excluding bool, and ``collapsed`` must
        be a bool. Invalid values raise ``ValueError`` without changing state.
        Setting the current state again is accepted and idempotent. The node
        does not need to exist in Graph. The change is committed before this
        method returns unless the caller supplied an active transaction.
        """
        ...


def open_graph_ui(connection: sqlite3.Connection) -> GraphUIAPI:
    """Open persistent graph UI state using an existing connection.

    Create the parameters and collapsed-node tables if needed and preserve
    existing state. The layout table is created on the first layout write.
    The graph UI borrows the supplied connection but does not own or
    close it. It uses its own tables and does not inspect or modify graph data.
    Mutations commit when no transaction was active on entry; otherwise they
    join the caller's transaction without committing or rolling it back.
    """
    ...


def open_graph_view(
    connection: sqlite3.Connection, *, active_container_id: str, selected_node: int | None,
) -> GraphUIAPI:
    """Open independent in-memory navigation over initialized Graph UI storage.

    Start with the supplied container ID and selection. Read and write all
    presentation settings through the supplied connection as with
    ``open_graph_ui``. Navigation is never synchronized with persisted records
    or another view. The view borrows the connection and creates no tables.
    """
    ...
