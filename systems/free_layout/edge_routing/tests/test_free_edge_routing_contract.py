"""Contract tests for orthogonal routing around fixed node bounds."""

import pytest

from systems.free_layout.edge_routing import EdgeRoute, NodeBounds, route_edges


def _contains(bounds, point):
    x, y = point
    return bounds.left <= x <= bounds.right and bounds.top <= y <= bounds.bottom


def _assert_valid_route(bounds, route):
    source, target = route.connection
    points = route.points
    assert points is not None and len(points) >= 2
    for node, endpoint, exterior in ((source, points[0], points[1]), (target, points[-1], points[-2])):
        rect = bounds[node]
        x, y = endpoint
        dx = (exterior[0] > x) - (exterior[0] < x)
        dy = (exterior[1] > y) - (exterior[1] < y)
        mid_x, mid_y = (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
        assert ((x, y), (dx, dy)) in (
            ((rect.left, mid_y), (-1, 0)), ((rect.right, mid_y), (1, 0)),
            ((mid_x, rect.top), (0, -1)), ((mid_x, rect.bottom), (0, 1)),
        )
        assert all(other == node or not _contains(area, endpoint) for other, area in bounds.items())

    walk = [points[0]]
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        assert (x1 == x2) != (y1 == y2)
        dx = (x2 > x1) - (x2 < x1)
        dy = (y2 > y1) - (y2 < y1)
        distance = abs(x2 - x1) + abs(y2 - y1)
        walk.extend((x1 + step * dx, y1 + step * dy) for step in range(1, distance + 1))
    assert all(not _contains(rect, cell) for cell in walk[1:-1] for rect in bounds.values())
    return len(walk) - 1


@pytest.mark.parametrize("endpoint, attachment", [
    ((-6, 0), (-2, 0)), ((6, 0), (2, 0)), ((0, -6), (0, -2)), ((0, 6), (0, 2)),
])
def test_routes_can_use_all_four_sides_in_either_direction(endpoint, attachment):
    x, y = endpoint
    bounds = {1: NodeBounds(-2, -2, 2, 2), 2: NodeBounds(x, y, x, y)}

    assert route_edges(bounds, [(1, 2), (2, 1)]) == (
        EdgeRoute((1, 2), (attachment, endpoint)),
        EdgeRoute((2, 1), (endpoint, attachment)),
    )


def test_directly_adjacent_nodes_connect_without_an_empty_grid_cell():
    bounds = {1: NodeBounds(0, 0, 1, 2), 2: NodeBounds(2, 0, 3, 2)}

    route, = route_edges(bounds, [(1, 2)])

    assert _assert_valid_route(bounds, route) == 1
    assert route.points == ((1, 1), (2, 1))


def test_misaligned_touching_faces_cannot_attach_away_from_their_centers():
    bounds = {1: NodeBounds(0, 0, 1, 2), 2: NodeBounds(2, 1, 3, 3)}

    route, = route_edges(bounds, [(1, 2)])

    assert _assert_valid_route(bounds, route) == 5


def test_even_dimensions_choose_the_smaller_middle_cell_on_each_axis():
    bounds = {1: NodeBounds(-8, -6, -5, -3), 2: NodeBounds(-2, -6, 1, -3), 3: NodeBounds(-8, 0, -5, 3)}

    assert route_edges(bounds, [(1, 2), (3, 1)]) == (
        EdgeRoute((1, 2), ((-5, -5), (-2, -5))),
        EdgeRoute((3, 1), ((-7, 0), (-7, -3))),
    )


def test_blocked_center_port_requires_using_another_side():
    bounds = {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(8, 0, 12, 4), 3: NodeBounds(5, 2, 5, 2)}

    route, = route_edges(bounds, [(1, 2)])

    _assert_valid_route(bounds, route)
    assert route.points[0] != (4, 2)


def test_uses_fewest_turns_between_equally_short_routes():
    bounds = {1: NodeBounds(-2, -3, -2, -3), 2: NodeBounds(3, 1, 3, 1)}

    route, = route_edges(bounds, [(1, 2)])

    assert _assert_valid_route(bounds, route) == 9
    assert len(route.points) == 3


def test_centers_vertical_channel_between_columns_with_equally_short_routes():
    bounds = {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(18, 1, 22, 5)}

    forward, reverse = route_edges(bounds, [(1, 2), (2, 1)])

    assert _assert_valid_route(bounds, forward) == 15
    assert forward.points == ((4, 2), (11, 2), (11, 3), (18, 3))
    assert reverse.points == tuple(reversed(forward.points))


def test_centers_horizontal_channel_between_rows_with_equally_short_routes():
    bounds = {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(1, 18, 5, 22)}

    route, = route_edges(bounds, [(1, 2)])

    assert _assert_valid_route(bounds, route) == 15
    assert route.points == ((2, 4), (2, 11), (3, 11), (3, 18))


def test_an_even_gap_uses_either_middle_column_deterministically():
    bounds = {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(19, 1, 23, 5)}
    edges = [(1, 2), (2, 1)]

    routes = route_edges(bounds, edges)

    for route in routes:
        assert _assert_valid_route(bounds, route) == 16
    assert routes == (
        EdgeRoute((1, 2), ((4, 2), (12, 2), (12, 3), (19, 3))),
        EdgeRoute((2, 1), ((19, 3), (11, 3), (11, 2), (4, 2))),
    )
    assert route_edges(dict(reversed(tuple(bounds.items()))), edges) == routes


def test_uses_an_open_channel_when_an_obstacle_blocks_the_middle():
    bounds = {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(18, 1, 22, 5), 3: NodeBounds(11, 2, 11, 2)}

    route, = route_edges(bounds, [(1, 2)])

    assert _assert_valid_route(bounds, route) == 15
    assert len(route.points) == 4
    assert route.points[1][0] == route.points[2][0] in (7, 8, 14, 15)


def test_bends_keep_clearance_when_no_column_channel_is_available():
    bounds = {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(18, 1, 22, 5), 3: NodeBounds(0, 25, 22, 25)}

    route, = route_edges(bounds, [(1, 2)])

    assert _assert_valid_route(bounds, route) == 15
    assert len(route.points) == 4
    assert 7 <= route.points[1][0] == route.points[2][0] <= 15


def test_straight_aligned_connection_stays_direct_across_a_wide_gap():
    bounds = {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(18, 0, 22, 4)}

    assert route_edges(bounds, [(1, 2)]) == (EdgeRoute((1, 2), ((4, 2), (18, 2))),)


def test_detours_outside_the_node_extent_and_never_uses_an_obstacle_boundary():
    bounds = {
        1: NodeBounds(0, 0, 0, 0),
        2: NodeBounds(4, 0, 4, 0),
        3: NodeBounds(2, -2, 2, 2),
    }

    route, = route_edges(bounds, [(1, 2)])

    assert _assert_valid_route(bounds, route) == 10
    assert len(route.points) == 4
    assert any(abs(y) == 3 for _, y in route.points)


def test_routes_cross_and_preserve_cycles_parallel_edges_and_connection_order():
    bounds = {
        1: NodeBounds(-2, 0, -2, 0), 2: NodeBounds(2, 0, 2, 0),
        3: NodeBounds(0, -2, 0, -2), 4: NodeBounds(0, 2, 0, 2),
    }
    connections = [(1, 2), (3, 4), (2, 1), (2, 3), (4, 1), (1, 2)]

    routes = route_edges(bounds, iter(connections))

    assert [route.connection for route in routes] == connections
    assert routes[0].points == ((-2, 0), (2, 0))
    assert routes[1].points == ((0, -2), (0, 2))
    assert routes[2].points == tuple(reversed(routes[0].points))
    assert routes[5] == routes[0]
    for route in routes:
        _assert_valid_route(bounds, route)
    assert route_edges(dict(reversed(tuple(bounds.items()))), connections) == routes
    assert route_edges(bounds, reversed(connections)) == tuple(reversed(routes))


def test_reports_unroutable_connection_without_losing_other_routes():
    bounds = {
        1: NodeBounds(0, 0, 0, 0),
        2: NodeBounds(5, 0, 5, 0),
        3: NodeBounds(-2, -2, 2, -2),
        4: NodeBounds(-2, 2, 2, 2),
        5: NodeBounds(-2, -1, -2, 1),
        6: NodeBounds(2, -1, 2, 1),
        7: NodeBounds(6, 0, 6, 0),
    }

    assert route_edges(bounds, [(1, 2), (2, 7), (2, 1)]) == (
        EdgeRoute((1, 2), None), EdgeRoute((2, 7), ((5, 0), (6, 0))), EdgeRoute((2, 1), None),
    )


def test_self_connection_leaves_the_node_and_returns_at_a_different_point():
    bounds = {1: NodeBounds(0, 0, 3, 2), 2: NodeBounds(8, 8, 8, 8)}

    loop, impossible = route_edges(bounds, [(1, 1), (2, 2)])

    assert _assert_valid_route(bounds, loop) == 6
    assert loop.points[0] != loop.points[-1]
    assert impossible == EdgeRoute((2, 2), None)


def test_overlapping_nodes_cannot_use_points_shared_between_them():
    bounds = {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(1, 1, 3, 3)}

    assert route_edges(bounds, [(1, 2), (2, 1)]) == (EdgeRoute((1, 2), None), EdgeRoute((2, 1), None))


def test_routes_long_straight_distance_without_expanding_the_points():
    gap = 10**12
    bounds = {1: NodeBounds(-gap, 0, -gap + 1, 2), 2: NodeBounds(gap, 0, gap + 1, 2)}

    assert route_edges(bounds, [(1, 2)]) == (EdgeRoute((1, 2), ((-gap + 1, 1), (gap, 1))),)


@pytest.mark.parametrize("bounds, connections", [
    ({True: NodeBounds(0, 0, 0, 0)}, []),
    ({1: NodeBounds(0, 0, -1, 0)}, []),
    ({1: NodeBounds(0, False, 0, 0)}, []),
    ({1: NodeBounds(0, 0, 0, 0)}, [(1, 2)]),
    ({1: NodeBounds(0, 0, 0, 0)}, [(1, True)]),
    ({1: NodeBounds(0, 0, 0, 0)}, [(1,)]),
])
def test_rejects_invalid_input(bounds, connections):
    with pytest.raises(ValueError):
        route_edges(bounds, connections)


def test_empty_input_produces_no_routes():
    assert route_edges({}, iter(())) == ()
