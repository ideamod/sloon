from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cache
from heapq import heappop, heappush

from ..spec.schema import Connection, EdgeRoute, NodeBounds, Point


_DIRECTIONS = ((-1, 0), (0, -1), (1, 0), (0, 1))
_START = -1
_State = tuple[Point, int]
_Cost = tuple[int, int, int, int]
_Path = tuple[_Cost, tuple[Point, ...]]
_Ports = dict[Point, set[int]]


def _grid_axis(coordinates: Iterable[int], spans: Iterable[tuple[int, int]]) -> tuple[tuple[int, ...], tuple[int, ...]]:
    # Merge projected node bands, keeping both middle grid lines of each gap.
    centers = []
    end = None
    for left, right in sorted(spans):
        if end is not None and left > end + 1:
            centers.append(end + left)  # Twice the center of the open gap.
        end = right if end is None else max(end, right)

    # Keep port and obstacle lines and nearby clearance options. Long
    # unobstructed runs between kept lines become weighted grid steps.
    lines = {value + offset for value in coordinates for offset in range(-3, 4)}
    for center in centers:
        lines.update((center // 2, (center + 1) // 2))
    axis = tuple(sorted(lines))
    costs = tuple(min((abs(2 * value - center) // 2 for center in centers), default=0) for value in axis)
    return axis, costs


def _side_centers(rect: NodeBounds) -> tuple[Point, ...]:
    center_x = (rect.left + rect.right) // 2
    center_y = (rect.top + rect.bottom) // 2
    # Match the outward headings in _DIRECTIONS.
    return ((rect.left, center_y), (center_x, rect.top), (rect.right, center_y), (center_x, rect.bottom))


@dataclass
class _Grid:
    columns: tuple[int, ...]
    rows: tuple[int, ...]
    column_costs: tuple[int, ...]
    row_costs: tuple[int, ...]
    occupied: dict[Point, int | None]
    attachments: dict[int, _Ports]
    bounds: tuple[NodeBounds, ...]
    bend_costs: dict[Point, tuple[int, int]] = field(default_factory=dict)

    def point(self, cell: Point) -> Point:
        column, row = cell
        return self.columns[column], self.rows[row]

    def neighbors(self, cell: Point) -> Iterable[tuple[Point, int, int]]:
        column, row = cell
        for heading, (dx, dy) in enumerate(_DIRECTIONS):
            next_column, next_row = column + dx, row + dy
            if 0 <= next_column < len(self.columns) and 0 <= next_row < len(self.rows):
                length = abs(self.columns[next_column] - self.columns[column]) + abs(
                    self.rows[next_row] - self.rows[row]
                )
                yield (next_column, next_row), heading, length

    def bend_cost(self, cell: Point) -> tuple[int, int]:
        if cell not in self.bend_costs:
            column, row = cell
            x, y = self.point(cell)
            clearance = min(
                max(rect.left - x, x - rect.right, 0) + max(rect.top - y, y - rect.bottom, 0)
                for rect in self.bounds
            )
            self.bend_costs[cell] = (
                self.column_costs[column] + self.row_costs[row], max(0, 3 - clearance),
            )
        return self.bend_costs[cell]


def _build_grid(bounds: Mapping[int, NodeBounds]) -> _Grid:
    ports = {node: _side_centers(rect) for node, rect in bounds.items()}
    columns, column_costs = _grid_axis(
        (x for points in ports.values() for x, _ in points),
        ((rect.left, rect.right) for rect in bounds.values()),
    )
    rows, row_costs = _grid_axis(
        (y for points in ports.values() for _, y in points),
        ((rect.top, rect.bottom) for rect in bounds.values()),
    )
    column_indices = {value: index for index, value in enumerate(columns)}
    row_indices = {value: index for index, value in enumerate(rows)}
    occupied: dict[Point, int | None] = {}
    for node, rect in sorted(bounds.items()):
        left, right = column_indices[rect.left], column_indices[rect.right]
        top, bottom = row_indices[rect.top], row_indices[rect.bottom]
        for column in range(left, right + 1):
            for row in range(top, bottom + 1):
                cell = (column, row)
                occupied[cell] = node if cell not in occupied else None

    attachments: dict[int, _Ports] = {node: {} for node in bounds}
    for node, points in ports.items():
        for heading, (x, y) in enumerate(points):
            cell = (column_indices[x], row_indices[y])
            if occupied[cell] == node:
                attachments[node].setdefault(cell, set()).add(heading)
    return _Grid(columns, rows, column_costs, row_costs, occupied, attachments, tuple(bounds.values()))


def _route_points(grid: _Grid, end: _State, previous: dict[_State, _State]) -> tuple[Point, ...]:
    points = [grid.point(end[0])]
    while end in previous:
        parent = previous[end]
        if parent[1] != end[1]:
            points.append(grid.point(parent[0]))
        end = parent
    return tuple(reversed(points))


def _shortest_path(
    grid: _Grid, starts: _Ports, targets: _Ports, *, loop_origin: Point | None = None,
) -> _Path | None:
    if not starts:
        return None

    approaches = []
    for target, sides in targets.items():
        if target == loop_origin:
            continue
        for approach, side, step in grid.neighbors(target):
            if side not in sides:
                continue
            # An occupied approach can only be used by a directly facing source port.
            if approach in grid.occupied and (side + 2) % len(_DIRECTIONS) not in starts.get(approach, ()):
                continue
            x, y = grid.point(approach)
            approaches.append((x, y, step))
    if not approaches:
        return None

    @cache
    def remaining_length(cell: Point) -> int:
        # Ignore intervening obstacles while allowing for the required final step.
        x, y = grid.point(cell)
        return min(abs(x - tx) + abs(y - ty) + step for tx, ty, step in approaches)

    # Accumulated penalties are lower bounds on the final penalties. If those
    # bounds tie with a goal, a shorter prefix still sorts ahead of the goal.
    # Equal-cost arrivals at a state come from the same cell and traveled
    # length, so their predecessors keep the original score and state order.
    queue: list[tuple[int, int, int, int, int, _State]] = []
    costs: dict[_State, _Cost] = {}
    previous: dict[_State, _State] = {}
    for start in starts:
        state = (start, _START)
        costs[state] = (0, 0, 0, 0)
        heappush(queue, (remaining_length(start), 0, 0, 0, 0, state))

    while queue:
        _, turns, channel_cost, clearance_cost, length, state = heappop(queue)
        cost = (length, turns, channel_cost, clearance_cost)
        if costs[state] != cost:
            continue
        cell, heading = state
        if heading != _START and cell in targets:
            return cost, _route_points(grid, state, previous)

        for following, direction, step in grid.neighbors(cell):
            if heading == _START and direction not in starts[cell]:
                continue
            occupied = following in grid.occupied
            if occupied:
                incoming_side = (direction + 2) % len(_DIRECTIONS)
                if following not in targets or incoming_side not in targets[following]:
                    continue
                if following == loop_origin:
                    continue
            turned = heading not in (_START, direction)
            off_center, near_boundary = grid.bend_cost(cell) if turned else (0, 0)
            candidate = (
                length + step, turns + turned,
                channel_cost + off_center, clearance_cost + near_boundary,
            )
            next_state = (following, direction)
            known = costs.get(next_state)
            if known is None or candidate < known:
                costs[next_state] = candidate
                previous[next_state] = state
                estimate = candidate[0] if occupied else candidate[0] + remaining_length(following)
                heappush(queue, (estimate, candidate[1], candidate[2], candidate[3], candidate[0], next_state))
    return None


def _route_connection(grid: _Grid, source: int, target: int) -> _Path | None:
    starts = grid.attachments[source]
    targets = grid.attachments[target]
    if not targets:
        return None
    if source != target:
        return _shortest_path(grid, starts, targets)
    if len(starts) < 2:
        return None

    best = None
    for origin, headings in starts.items():
        path = _shortest_path(grid, {origin: headings}, targets, loop_origin=origin)
        if path is not None and (best is None or path < best):
            best = path
    return best


def route_edges(
    bounds: Mapping[int, NodeBounds], connections: Iterable[Connection],
) -> tuple[EdgeRoute, ...]:
    for node, rect in bounds.items():
        if type(node) is not int:
            raise ValueError("node IDs must be integers")
        if not isinstance(rect, NodeBounds) or any(
            type(value) is not int for value in (rect.left, rect.top, rect.right, rect.bottom)
        ):
            raise ValueError("node bounds must be NodeBounds with integer coordinates")
        if rect.left > rect.right or rect.top > rect.bottom:
            raise ValueError("node bounds must not be inverted")

    edges = tuple(connections)
    for edge in edges:
        if not isinstance(edge, tuple) or len(edge) != 2 or any(type(node) is not int for node in edge):
            raise ValueError("connections must be pairs of integer node IDs")
        if edge[0] not in bounds or edge[1] not in bounds:
            raise ValueError("connection endpoints must refer to existing nodes")
    if not edges:
        return ()

    grid = _build_grid(bounds)
    results = []
    for source, target in edges:
        path = _route_connection(grid, source, target)
        results.append(EdgeRoute((source, target), path[1] if path is not None else None))
    return tuple(results)
