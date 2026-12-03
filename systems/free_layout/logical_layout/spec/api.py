"""Public contract for Free Logical Layout."""

from collections.abc import Iterable

from .schema import FreeLogicalLayout, NodeCoordinates


def calculate_free_layout(nodes: Iterable[NodeCoordinates]) -> FreeLogicalLayout:
    """Calculate an immutable logical layout from explicit node coordinates.

    X denotes a column and Y denotes a row. Both axes accept negative, zero,
    and positive integers. Place each node in one cell and preserve input order.
    Distinct nodes may share a cell and all placements are retained.
    Subtract the minimum X from every column and the minimum Y from every row.
    This preserves relative positions, distances, and empty rows and columns
    while leaving the supplied coordinates intact.

    Empty input yields an empty layout. Raise ValueError for entries other
    than NodeCoordinates, non-integer IDs or coordinates (including booleans),
    or duplicate IDs.

    The caller owns coordinate initialization, movement, and display choices.
    The calculation uses only node IDs and coordinates.
    """
    ...
