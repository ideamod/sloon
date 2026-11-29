"""Public immutable projection types for Mind Map Projection."""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class DisplayForest:
    """Ordered root IDs and ordered child IDs for every tree node.

    The child mapping includes leaves with empty child tuples. The links
    describe display parentage independent of stored connection direction.
    """

    roots: tuple[int, ...]
    children: Mapping[int, tuple[int, ...]]


@dataclass(frozen=True)
class MindMapProjection:
    """Complete and visible display forests with derived connection state.

    Edges retain their stored direction. Omitted edges and their endpoints
    are computed before collapse. Collapsed branches are visible nodes with
    hidden display-tree children.
    """

    forest: DisplayForest
    visible_forest: DisplayForest
    nodes: tuple[int, ...]
    edges: tuple[tuple[int, int], ...]
    omitted_edges: tuple[tuple[int, int], ...]
    omitted_node_ids: frozenset[int]
    collapsed_node_ids: frozenset[int]
    collapsed_branch_ids: frozenset[int]
