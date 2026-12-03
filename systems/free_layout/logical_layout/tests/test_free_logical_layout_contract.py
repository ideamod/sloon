"""Contract tests for laying out nodes from explicit coordinates."""

import pytest

from systems.free_layout.logical_layout import (
    FreeLogicalLayout,
    NodeCoordinates,
    NodePlacement,
    calculate_free_layout,
)


def test_normalizes_each_axis_and_preserves_input_order_and_gaps():
    nodes = [
        NodeCoordinates(30, 5, 0),
        NodeCoordinates(10, -3, 4),
        NodeCoordinates(20, 0, -2),
        NodeCoordinates(40, 5, -2),
    ]

    layout = calculate_free_layout(nodes)

    assert layout.placements == (
        NodePlacement(30, 8, 2),
        NodePlacement(10, 0, 6),
        NodePlacement(20, 3, 0),
        NodePlacement(40, 8, 0),
    )
    assert [(node.node_id, node.x, node.y) for node in nodes] == [
        (30, 5, 0), (10, -3, 4), (20, 0, -2), (40, 5, -2),
    ]
    nodes.clear()
    assert len(layout.placements) == 4


def test_normalizes_positive_minima_and_accepts_a_single_pass_iterable():
    nodes = iter((NodeCoordinates(1, 10, 20), NodeCoordinates(2, 13, 26)))

    assert calculate_free_layout(nodes).placements == (
        NodePlacement(1, 0, 0),
        NodePlacement(2, 3, 6),
    )


def test_preserves_large_logical_gaps():
    gap = 10**12
    nodes = (NodeCoordinates(1, -gap, -gap), NodeCoordinates(2, 0, 0))

    assert calculate_free_layout(nodes).placements == (
        NodePlacement(1, 0, 0),
        NodePlacement(2, gap, gap),
    )


def test_single_node_occupies_the_origin():
    assert calculate_free_layout((NodeCoordinates(1, 8, -9),)).placements == (
        NodePlacement(1, 0, 0),
    )


def test_empty_input_produces_an_empty_layout():
    assert calculate_free_layout(()) == FreeLogicalLayout(placements=())


def test_retains_distinct_nodes_sharing_a_normalized_cell():
    nodes = (NodeCoordinates(2, -4, 2), NodeCoordinates(5, 0, -3), NodeCoordinates(1, -4, 2))

    assert calculate_free_layout(nodes).placements == (
        NodePlacement(2, 0, 5), NodePlacement(5, 4, 0), NodePlacement(1, 0, 5),
    )


@pytest.mark.parametrize("y", [0, 1])
def test_rejects_duplicate_node_ids(y):
    nodes = (NodeCoordinates(1, 0, 0), NodeCoordinates(1, 0, y))

    with pytest.raises(ValueError, match="duplicate node ID"):
        calculate_free_layout(nodes)


@pytest.mark.parametrize("node", [
    (1, 0, 0),
    NodeCoordinates("1", 0, 0),
    NodeCoordinates(1, 0.5, 0),
    NodeCoordinates(1, 0, True),
])
def test_rejects_invalid_coordinate_entries(node):
    with pytest.raises(ValueError):
        calculate_free_layout((node,))
