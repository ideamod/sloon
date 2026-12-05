import pytest

from systems.free_layout.edge_routing import EdgeRoute, NodeBounds, route_edges
from systems.free_layout.edge_routing.impl import edge_routing as routing


@pytest.mark.parametrize(("bounds", "points"), [
    ({1: NodeBounds(0, 0, 0, 0), 2: NodeBounds(8, 0, 8, 0)}, ((0, 0), (8, 0))),
    ({1: NodeBounds(0, 0, 1, 2), 2: NodeBounds(2, 0, 3, 2)}, ((1, 1), (2, 1))),
    ({1: NodeBounds(0, 0, 0, 0), 2: NodeBounds(6, 3, 6, 3)}, ((0, 0), (0, 3), (6, 3))),
    (
        {
            1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(18, 1, 22, 5),
            3: NodeBounds(12, 2, 17, 2), 4: NodeBounds(5, 3, 10, 3),
        },
        ((4, 2), (11, 2), (11, 3), (18, 3)),
    ),
    (
        {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(18, 0, 22, 4), 3: NodeBounds(4, 2, 5, 2)},
        ((2, 0), (2, -1), (20, -1), (20, 0)),
    ),
    (
        {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(18, 0, 22, 4), 3: NodeBounds(5, 2, 5, 2)},
        ((2, 0), (2, -1), (20, -1), (20, 0)),
    ),
    (
        {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(18, 1, 22, 5), -1: NodeBounds(11, 2, 11, 2)},
        ((4, 2), (8, 2), (8, 3), (18, 3)),
    ),
    (
        {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(18, 1, 22, 5), 3: NodeBounds(0, 25, 22, 25)},
        ((4, 2), (15, 2), (15, 3), (18, 3)),
    ),
    (
        {1: NodeBounds(0, 0, 4, 4), 2: NodeBounds(10**12, 1, 10**12 + 4, 5)},
        ((4, 2), (500_000_000_002, 2), (500_000_000_002, 3), (10**12, 3)),
    ),
], ids=["straight", "adjacent", "one-bend", "narrow", "overlap", "blocked-port", "id-obstacle", "clearance", "wide"])
def test_certified_segments_route_without_building_grid(monkeypatch, bounds, points):
    def unexpected_grid(_):
        pytest.fail("A certified route should not build the routing grid")

    monkeypatch.setattr(routing, "_build_grid", unexpected_grid)
    expected = (EdgeRoute((1, 2), points),)
    assert route_edges(bounds, [(1, 2)]) == expected
    assert route_edges(dict(reversed(tuple(bounds.items()))), [(1, 2)]) == expected


def test_uncertified_detour_and_self_loop_share_the_fallback_grid(monkeypatch):
    bounds = {
        1: NodeBounds(0, 0, 0, 0), 2: NodeBounds(4, 0, 4, 0),
        3: NodeBounds(2, -2, 2, 2), 4: NodeBounds(10, 10, 13, 12),
    }
    original_build = routing._build_grid
    original_route = routing._route_connection
    grid_builds = []
    fallback = []

    def record_build(nodes):
        grid = original_build(nodes)
        grid_builds.append(grid)
        return grid

    def record_fallback(grid, source, target):
        fallback.append((source, target))
        return original_route(grid, source, target)

    monkeypatch.setattr(routing, "_build_grid", record_build)
    monkeypatch.setattr(routing, "_route_connection", record_fallback)
    detour, loop = route_edges(bounds, [(1, 2), (4, 4)])
    assert detour.points == ((0, 0), (0, 3), (4, 3), (4, 0))
    assert loop.points is not None and loop.points[0] != loop.points[-1]
    assert len(grid_builds) == 1
    assert fallback == [(1, 2), (4, 4)]
