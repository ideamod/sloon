from collections.abc import Iterable

from ..spec.schema import FreeLogicalLayout, NodeCoordinates, NodePlacement


def calculate_free_layout(nodes: Iterable[NodeCoordinates]) -> FreeLogicalLayout:
    coordinates = tuple(nodes)
    if not coordinates:
        return FreeLogicalLayout(())

    node_ids: set[int] = set()
    for node in coordinates:
        if not isinstance(node, NodeCoordinates):
            raise ValueError("each node must be a NodeCoordinates value")
        if type(node.node_id) is not int:
            raise ValueError("node IDs must be integers")
        if type(node.x) is not int or type(node.y) is not int:
            raise ValueError("node coordinates must be integers")
        if node.node_id in node_ids:
            raise ValueError(f"duplicate node ID {node.node_id}")
        node_ids.add(node.node_id)

    min_x = min(node.x for node in coordinates)
    min_y = min(node.y for node in coordinates)
    return FreeLogicalLayout(tuple(
        NodePlacement(node.node_id, node.x - min_x, node.y - min_y)
        for node in coordinates
    ))
