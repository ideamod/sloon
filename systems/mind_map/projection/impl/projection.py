"""Pure visible graph projection implementation."""

from __future__ import annotations

from types import MappingProxyType

from ..spec.schema import DisplayForest, MindMapProjection


def filter_container_graph(
    nodes: list[int],
    edges: list[tuple[int, int]],
    properties: dict[int, dict[str, str]],
    active_container_id: str,
) -> tuple[list[int], list[tuple[int, int]], str]:
    effective_id = active_container_id
    if effective_id:
        parents = {
            str(node_id): properties[node_id].get("container_id", "")
            for node_id in nodes
            if properties.get(node_id, {}).get("type") == "container"
        }
        visited = set()
        current = effective_id
        while current:
            if current in visited or current not in parents:
                effective_id = ""
                break
            visited.add(current)
            current = parents[current]

    members = [
        node_id for node_id in nodes
        if properties.get(node_id, {}).get("container_id", "") == effective_id
    ]
    member_ids = set(members)
    internal_edges = [
        (source, target) for source, target in edges
        if source in member_ids and target in member_ids
    ]
    return members, internal_edges, effective_id


def _validate_inputs(
    nodes: object,
    edges: object,
    collapsed_node_ids: object,
) -> tuple[list[int], list[tuple[int, int]], set[int]]:
    if not isinstance(nodes, list):
        raise ValueError("nodes must be a list")
    if any(type(node_id) is not int for node_id in nodes):
        raise ValueError("node IDs must be integers")
    if len(set(nodes)) != len(nodes):
        raise ValueError("node IDs must be unique")

    if not isinstance(edges, list):
        raise ValueError("edges must be a list")
    known_nodes = set(nodes)
    validated_edges: list[tuple[int, int]] = []
    seen_edges: set[tuple[int, int]] = set()
    for edge in edges:
        if not isinstance(edge, tuple) or len(edge) != 2:
            raise ValueError("each edge must be a pair")
        source, target = edge
        if type(source) is not int or type(target) is not int:
            raise ValueError("edge endpoints must be integers")
        if source not in known_nodes or target not in known_nodes:
            raise ValueError("edge endpoint does not exist")
        if edge in seen_edges:
            raise ValueError("edges must be unique")
        seen_edges.add(edge)
        validated_edges.append(edge)

    if type(collapsed_node_ids) is not set:
        raise ValueError("collapsed_node_ids must be a set")
    if any(type(node_id) is not int for node_id in collapsed_node_ids):
        raise ValueError("collapsed node IDs must be integers")

    return nodes, validated_edges, collapsed_node_ids


def _weight(value: str) -> int:
    if not isinstance(value, str):
        return 0
    try:
        return int(value)
    except ValueError:
        return 0


def calculate_mind_map_projection(
    nodes: list[int],
    edges: list[tuple[int, int]],
    collapsed_node_ids: set[int],
    properties: dict[int, dict[str, str]] | None = None,
    active_container_id: str = "",
) -> MindMapProjection:
    nodes, edges, collapsed = _validate_inputs(nodes, edges, collapsed_node_ids)
    properties = {} if properties is None else properties
    members, internal_edges, _ = filter_container_graph(
        nodes, edges, properties, active_container_id,
    )
    node_priority = {
        node: (-_weight(properties.get(node, {}).get("weight", "0")), node)
        for node in members
    }
    incoming = {target for _, target in internal_edges}
    root_order = sorted(
        members,
        key=lambda node: (
            -_weight(properties.get(node, {}).get("h_weight", "0")),
            node in incoming,
            node,
        ),
    )

    # An undirected neighbor can have two original directed connections.
    neighbors: dict[int, dict[int, tuple[int, int]]] = {node: {} for node in members}
    for source, target in sorted(internal_edges):
        if source != target:
            edge = (source, target)
            neighbors[source].setdefault(target, edge)
            neighbors[target].setdefault(source, edge)
    neighbor_order = {
        node: sorted(adjacency, key=node_priority.__getitem__, reverse=True)
        for node, adjacency in neighbors.items()
    }

    roots: list[int] = []
    children: dict[int, list[int]] = {}
    parent_edges: dict[int, tuple[int, int]] = {}
    for root in root_order:
        if root in children:
            continue
        roots.append(root)
        pending = [(root, None)]
        while pending:
            node, parent = pending.pop()
            if node in children:
                continue
            children[node] = []
            if parent is not None:
                children[parent].append(node)
                parent_edges[node] = neighbors[parent][node]
            pending.extend(
                (neighbor, node)
                for neighbor in neighbor_order[node]
                if neighbor not in children
            )

    roots.sort(key=node_priority.__getitem__)
    tree_edges = set(parent_edges.values())
    omitted_edges = tuple(sorted(set(internal_edges) - tree_edges))
    visible_children: dict[int, tuple[int, ...]] = {}
    visible_tree_edges: set[tuple[int, int]] = set()
    collapsed_branches: set[int] = set()
    pending_visible = roots[::-1]
    while pending_visible:
        node = pending_visible.pop()
        if node in parent_edges:
            visible_tree_edges.add(parent_edges[node])
        if node in collapsed and children[node]:
            visible_children[node] = ()
            collapsed_branches.add(node)
        else:
            visible_children[node] = tuple(children[node])
            pending_visible.extend(reversed(children[node]))

    ordered_roots = tuple(roots)
    return MindMapProjection(
        forest=DisplayForest(
            ordered_roots, MappingProxyType({node: tuple(ids) for node, ids in children.items()}),
        ),
        visible_forest=DisplayForest(ordered_roots, MappingProxyType(visible_children)),
        nodes=tuple(visible_children),
        edges=tuple(edge for edge in internal_edges if edge in visible_tree_edges),
        omitted_edges=omitted_edges,
        omitted_node_ids=frozenset(node for edge in omitted_edges for node in edge),
        collapsed_node_ids=frozenset(collapsed.intersection(children)),
        collapsed_branch_ids=frozenset(collapsed_branches),
    )


def calculate_reveal_plan(
    graph: MindMapProjection,
    target_node_id: int,
) -> tuple[int, ...] | None:
    if type(target_node_id) is not int:
        raise ValueError("target node ID must be an integer")
    if target_node_id not in graph.forest.children:
        return None
    if target_node_id in graph.visible_forest.children:
        return ()

    parents = {
        child: parent
        for parent, children in graph.forest.children.items()
        for child in children
    }
    planned = []
    current = target_node_id
    while current in parents:
        current = parents[current]
        if current in graph.collapsed_node_ids:
            planned.append(current)
    return tuple(reversed(planned))
