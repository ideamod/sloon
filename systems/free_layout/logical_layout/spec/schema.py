from dataclasses import dataclass


@dataclass(frozen=True)
class NodeCoordinates:
    """Explicit integer coordinates for a node identified by an integer ID."""

    node_id: int
    x: int
    y: int


@dataclass(frozen=True)
class NodePlacement:
    """A node's normalized, zero-based logical column and row."""

    node_id: int
    column: int
    row: int


@dataclass(frozen=True)
class FreeLogicalLayout:
    """Immutable snapshot of node placements in input order.

    Several placements can share a cell. Gaps between placement indices
    represent empty logical rows and columns.
    """

    placements: tuple[NodePlacement, ...]
