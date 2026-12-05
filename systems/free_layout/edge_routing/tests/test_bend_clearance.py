from systems.free_layout.edge_routing import NodeBounds
from systems.free_layout.edge_routing.impl.edge_routing import _build_grid


def test_bend_clearance_uses_physical_distance_to_inclusive_occupancy():
    grid = _build_grid({
        1: NodeBounds(0, 0, 4, 4),
        2: NodeBounds(4, 4, 6, 6),
        3: NodeBounds(8, 0, 8, 4),
        -1: NodeBounds(7, 5, 8, 5),
        4: NodeBounds(50, 50, 53, 53),
    })
    expected = {
        (0, 2): 3,  # Source side center.
        (4, 4): 3,  # Shared corner.
        (-1, -1): 1,
        (-2, -1): 0,
        (5, 2): 2,
        (6, 2): 1,
        (7, 2): 2,
        (8, 5): 3,  # ID row.
        (8, 6): 2,
        (9, 6): 1,
        (29, 2): 0,  # A wide compressed gap.
    }

    for (x, y), penalty in expected.items():
        cell = (grid.columns.index(x), grid.rows.index(y))
        assert grid.bend_cost(cell)[1] == penalty
