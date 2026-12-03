from dataclasses import dataclass


Point = tuple[int, int]
Connection = tuple[int, int]


@dataclass(frozen=True)
class NodeBounds:
    """Inclusive integer grid bounds, with X increasing right and Y increasing down.

    Equal opposite bounds describe a one-column or one-row node.
    """

    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True)
class EdgeRoute:
    """The result for one directed connection, given as (source ID, target ID).

    Points list the source side-center port, each turn, and the target port in
    travel order. Consecutive points are joined by straight orthogonal segments.
    None indicates that the connection could not be routed.
    """

    connection: Connection
    points: tuple[Point, ...] | None
