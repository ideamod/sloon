"""Public contract for routing connections around fixed rectangular nodes."""

from collections.abc import Iterable, Mapping

from .schema import Connection, EdgeRoute, NodeBounds


def route_edges(
    bounds: Mapping[int, NodeBounds], connections: Iterable[Connection],
) -> tuple[EdgeRoute, ...]:
    """Return one route result per connection, in input order.

    Nodes occupy all integer grid points within their inclusive bounds.
    Each node has one port at the center of each side. Round even-dimension
    centers toward the smaller coordinate. A thin node can have coincident
    ports with different outward directions. The first segment leaves the
    source port perpendicularly outward and the last approaches the target
    port perpendicularly inward. Attachments belong exclusively to their
    node, and intervening grid points must be free of all node bounds.
    Facing adjacent ports can connect directly. A self-connection must
    leave the node and return at a different port coordinate.

    Minimize total Manhattan length, then the number of turns. For equal
    length and turn count, favor bends aligned with the centers of open
    column and row gaps. A gap lies between occupied bands projected onto
    the relevant axis. Both middle cells of an even gap are equally centered.
    Prefer bends with clearance from node boundaries when the channel scores
    tie. Channel and clearance preferences never make a route invalid.

    Resolve remaining ties deterministically, independently of the order in
    which node bounds are supplied. Different equally scored routes may be
    selected by different routing strategies. A geometric shortcut may return
    a route only when its length and turn count are optimal across all usable
    port pairs and it honors the bend preferences above. Routes may leave the rectangle
    enclosing the nodes. Route each connection independently, allowing
    routes to cross or share segments and ports. Multiple edges, cycles, and edges in
    both directions are supported. An unroutable connection has points=None.

    Raise ValueError for non-integer node IDs or bounds, including booleans,
    inverted bounds, malformed connections, or unknown endpoints. Overlapping
    bounds are treated as occupied, and shared points cannot be attachments.
    Empty connections yield an empty result. Inputs are left intact.
    """
    ...
