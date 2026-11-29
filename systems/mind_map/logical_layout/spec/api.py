from typing import Protocol

from systems.mind_map.projection.spec.schema import DisplayForest

from .schema import MindMapLogicalLayout


class MindMapLogicalLayoutAPI(Protocol):
    @property
    def layout(self) -> MindMapLogicalLayout:
        """Return the calculated logical layout."""
        ...

    def get_component(self, node_id: int) -> int:
        """Return the zero-based component index.

        Raise KeyError if the node does not exist.
        """
        ...

    def get_column(self, node_id: int) -> int:
        """Return the zero-based global column index.

        Raise KeyError if the node does not exist.
        """
        ...

    def get_position(self, node_id: int) -> int:
        """Return the zero-based logical row within the node's component.

        Raise KeyError if the node does not exist.
        """
        ...

    def left(self, node_id: int) -> int | None:
        """Return the closest node in the nearest nonempty column
        to the left, or None.

        Prefer the closest global logical row; on ties,
        prefer the upper node.
        Raise KeyError for an unknown node.
        """
        ...

    def right(self, node_id: int) -> int | None:
        """Return the closest node in the nearest nonempty column
        to the right, or None.

        Prefer the closest global logical row; on ties,
        prefer the upper node.
        Raise KeyError for an unknown node.
        """
        ...

    def up(self, node_id: int) -> int | None:
        """Return the previous node in the same global column.

        Navigation crosses component boundaries.
        Return None at the top.
        Raise KeyError for an unknown node.
        """
        ...

    def down(self, node_id: int) -> int | None:
        """Return the next node in the same global column.

        Navigation crosses component boundaries.
        Return None at the bottom.
        Raise KeyError for an unknown node.
        """
        ...


def calculate_mind_map_layout(forest: DisplayForest) -> MindMapLogicalLayoutAPI:
    """Assign logical positions to the supplied visible display forest.

    Preserve the supplied root and child ordering. Place each root in column
    zero and each child one column to the right of its display parent. Place
    the first child in the same row as that parent. Place subsequent children
    immediately below the entire preceding sibling subtree. A leaf reserves
    one row. A branch reserves all rows occupied by its visible subtrees.
    Stack trees in root order without unused rows between their extents.

    Each node occupies one cell and appears exactly once. Sibling subtrees
    occupy disjoint row intervals. Parent-to-child connections cross only the
    adjacent column gap, and branch intervals from different parents in the
    same column are disjoint. Connections from the same parent can share one
    vertical segment within that gap.

    Use the supplied parentage exclusively. This calculation receives no
    connection directions, weights, or hidden links. Reject a malformed forest,
    including missing, repeated, or unreachable nodes, with ValueError.
    Return an immutable snapshot with explicit positions, occupied columns,
    and component row counts. Recalculate from scratch on each invocation.

    For navigation, global rows include preceding component row counts.
    Up and down traverse the same global column across trees. Left and right
    choose the closest global row in the nearest occupied column on that side,
    with ties selecting the upper node. Directional lookups are precomputed.
    """
    ...
