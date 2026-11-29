"""Public contract for calculating visible graph projections."""

from .schema import MindMapProjection


def filter_container_graph(
    nodes: list[int],
    edges: list[tuple[int, int]],
    properties: dict[int, dict[str, str]],
    active_container_id: str,
) -> tuple[list[int], list[tuple[int, int]], str]:
    """Return the active graph's nodes, edges, and effective container ID.

    Containers are nodes whose textual type property is exactly "container".
    A missing or empty container_id means root. Other values identify the
    immediate parent and match the decimal string form of that parent's ID.

    An active ID must identify a container with a chain of existing container
    parents ending at root. For missing or non-container references and cycles,
    use root as the effective active ID. This fallback never modifies inputs
    or persisted state. A missing properties entry is an empty property set.

    Keep only nodes whose properties.get("container_id", "") equals the
    effective ID, and only edges with both endpoints among those nodes.
    Preserve node and edge order. Apply this filter before constructing the
    display forest.
    """
    ...


def calculate_mind_map_projection(
    nodes: list[int],
    edges: list[tuple[int, int]],
    collapsed_node_ids: set[int],
    properties: dict[int, dict[str, str]] | None = None,
    active_container_id: str = "",
) -> MindMapProjection:
    """Construct the display forest and its visible projection.

    Filter membership through :func:`filter_container_graph`. Find components
    using undirected adjacency. Select each component's root by highest
    ``h_weight``, then prefer a node with no incoming internal connections,
    then prefer the smallest node ID. An internal self-loop counts as an
    incoming connection. Missing or invalid textual ``h_weight`` counts as
    zero. Positive and negative integers are supported.

    Order components by descending ``weight`` of the selected root, breaking
    ties by ascending root ID. Changing ``weight`` preserves root selection.

    Visit each component depth-first. Order neighbors by descending integer
    weight, breaking ties by ascending node ID. A missing or invalid textual
    weight counts as zero for both neighbor and component ordering. Use only
    ``weight`` and node ID to order neighbors.
    The connection used to discover a node becomes its display
    parent connection and retains its stored direction. For reciprocal
    connections to the same neighbor, use the lexicographically first directed
    pair. Every active node appears exactly once in the full forest.
    All remaining internal connections, including self-loops, are omitted.
    Report them in directed-pair order and mark both endpoints, including
    endpoints hidden by collapse. These marks are derived afresh on each call.

    After constructing the full forest, walk it in preorder, stopping below
    collapsed nodes. The visible forest contains the reached nodes and links
    between display parents and their visible children. Report the visible
    nodes in preorder, original directed edges in input order, and the visible
    collapsed nodes that have display children. Hidden links remain tree links.

    Node IDs must be unique integers and edges must be unique two-integer
    tuples referencing existing nodes. Nodes and edges must be lists. Collapse
    state is a set of integer IDs. Booleans are invalid and unknown collapsed
    IDs are ignored. Directed cycles and self-loops are accepted. Invalid
    graph input raises ValueError. This function never changes supplied inputs
    or persisted state.
    """
    ...


def calculate_reveal_plan(
    graph: MindMapProjection,
    target_node_id: int,
) -> tuple[int, ...] | None:
    """Return collapsed ancestors of the target in root-to-target order.

    Use the full display forest and its collapse state. Return None if the
    target is outside the forest, and an empty tuple if it is already visible.
    A collapsed target is already reached once its ancestors are expanded.
    Target IDs must be integers, excluding bool. Invalid IDs raise ValueError.
    This function does not mutate the projection or persist expansion.
    """
    ...
