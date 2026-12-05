from bisect import bisect_left
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import groupby
from operator import itemgetter

from ..spec.schema import NodeBounds, Point


_DIRECTIONS = ((-1, 0), (0, -1), (1, 0), (0, 1))
_Cost = tuple[int, int, int, int]
_Path = tuple[_Cost, tuple[Point, ...]]


def _gap_centers(spans: Iterable[tuple[int, int]]) -> tuple[int, ...]:
    centers = []
    end = None
    for left, right in sorted(spans):
        if end is not None and left > end + 1:
            centers.append(end + left)  # Twice the center of the open gap.
        end = right if end is None else max(end, right)
    return tuple(centers)


def _side_centers(rect: NodeBounds) -> tuple[Point, ...]:
    center_x = (rect.left + rect.right) // 2
    center_y = (rect.top + rect.bottom) // 2
    return ((rect.left, center_y), (center_x, rect.top), (rect.right, center_y), (center_x, rect.bottom))


def _distance(start: Point, end: Point) -> int:
    return abs(start[0] - end[0]) + abs(start[1] - end[1])


def _contains(rect: NodeBounds, point: Point) -> bool:
    x, y = point
    return rect.left <= x <= rect.right and rect.top <= y <= rect.bottom


def _best_channel(
    centers: tuple[int, ...], low: int, high: int, *, prefer_high: bool = False,
) -> tuple[int, int]:
    boundary = high if prefer_high else low
    if not centers:
        return 0, boundary
    # Only the centers on either side of the preferred boundary can minimize
    # the score closest to that boundary.
    index = bisect_left(centers, 2 * boundary)
    best = None
    for center in centers[max(0, index - 1):index + 1]:
        coordinate = max(low, min(high, (center + prefer_high) // 2))
        candidate = (abs(2 * coordinate - center) // 2, abs(coordinate - boundary), coordinate)
        if best is None or candidate < best:
            best = candidate
    assert best is not None
    return best[0], best[2]


@dataclass(frozen=True)
class _Port:
    point: Point
    outside: Point
    heading: int
    outside_free: bool

    def faces(self, point: Point) -> bool:
        axis = self.heading % 2
        step = _DIRECTIONS[self.heading][axis]
        return point[1 - axis] == self.point[1 - axis] and (point[axis] - self.point[axis]) * step > 0


class _SegmentRouter:
    def __init__(self, bounds: Mapping[int, NodeBounds], endpoints: Iterable[int]) -> None:
        self.rectangles = tuple(bounds.values())
        self.centers = (
            _gap_centers((rect.left, rect.right) for rect in self.rectangles),
            _gap_centers((rect.top, rect.bottom) for rect in self.rectangles),
        )
        self.projections = (
            tuple((rect.left, rect.right, rect.top, rect.bottom) for rect in self.rectangles),
            tuple((rect.top, rect.bottom, rect.left, rect.right) for rect in self.rectangles),
        )
        self.ports: dict[int, tuple[_Port, ...]] = {}
        for node in endpoints:
            ports = []
            for heading, point in enumerate(_side_centers(bounds[node])):
                if any(other != node and _contains(rect, point) for other, rect in bounds.items()):
                    continue
                dx, dy = _DIRECTIONS[heading]
                outside = (point[0] + dx, point[1] + dy)
                ports.append(_Port(point, outside, heading, not self._occupied(outside)))
            self.ports[node] = tuple(ports)

    def _occupied(self, point: Point) -> bool:
        return any(_contains(rect, point) for rect in self.rectangles)

    def _clear_segment(self, start: Point, end: Point) -> bool:
        left, right = sorted((start[0], end[0]))
        top, bottom = sorted((start[1], end[1]))
        return not any(
            rect.left <= right and left <= rect.right and rect.top <= bottom and top <= rect.bottom
            for rect in self.rectangles
        )

    def route(self, source: int, target: int) -> _Path | None:
        pairs = []
        adjacent = []
        for start in self.ports[source]:
            for end in self.ports[target]:
                if start.point == end.point:
                    continue
                if start.outside == end.point and end.outside == start.point:
                    adjacent.append((start.point, end.point))
                elif start.outside_free and end.outside_free:
                    pairs.append((2 + _distance(start.outside, end.outside), start, end))
        if adjacent:
            return (1, 0, 0, 0), min(adjacent)
        if not pairs:
            return None

        # Any non-adjacent route must include both outward stubs. A candidate
        # must attain the lowest lower bound across all eligible port pairs.
        length = min(distance for distance, _, _ in pairs)
        best = None
        for distance, start, end in pairs:
            if distance != length:
                continue
            path = self._candidate(start, end, length)
            if path is not None and (best is None or path < best):
                best = path
        return best

    def _candidate(self, start: _Port, end: _Port, length: int) -> _Path | None:
        axis = start.heading % 2
        if axis != end.heading % 2:
            bend = (end.point[0], start.point[1]) if axis == 0 else (start.point[0], end.point[1])
            if not start.faces(bend) or not end.faces(bend):
                return None
            if _distance(start.point, bend) + _distance(bend, end.point) != length:
                return None
            if not self._clear_segment(start.outside, bend) or not self._clear_segment(end.outside, bend):
                return None
            channel = sum(_best_channel(centers, coord, coord)[0] for coord, centers in zip(bend, self.centers))
            clearance = max(0, 3 - min(
                max(rect.left - bend[0], bend[0] - rect.right, 0) +
                max(rect.top - bend[1], bend[1] - rect.bottom, 0)
                for rect in self.rectangles
            ))
            return (length, 1, channel, clearance), (start.point, bend, end.point)

        if start.point[1 - axis] == end.point[1 - axis]:
            if start.faces(end.point) and end.faces(start.point) and self._clear_segment(start.outside, end.outside):
                return (length, 0, 0, 0), (start.point, end.point)
            return None
        return self._two_bends(start, end, axis, length)

    def _two_bends(self, start: _Port, end: _Port, axis: int, length: int) -> _Path | None:
        # An optimal middle leg must lie between the two stubs to attain the
        # length bound. Intersect this range with each port's outward ray.
        low, high = sorted((start.outside[axis], end.outside[axis]))
        for port in (start, end):
            if _DIRECTIONS[port.heading][axis] < 0:
                high = min(high, port.outside[axis])
            else:
                low = max(low, port.outside[axis])
        if low > high:
            return None

        first = start.outside[1 - axis]
        last = end.outside[1 - axis]
        rectangles = self.projections[axis]
        for left, right, top, bottom in rectangles:
            for port, row in ((start, first), (end, last)):
                if top <= row <= bottom:
                    if left > port.outside[axis]:
                        high = min(high, left - 1)
                    else:
                        low = max(low, right + 1)
        if low > high:
            return None

        # The sweep tracks blocked middle legs and the union of each bend's
        # distance-one and distance-two bands. Only the interval endpoints
        # matter, even when a free interval spans many physical coordinates.
        events = [(low, 0, 0), (high + 1, 0, 0)]

        def add_interval(left: int, right: int, band: int) -> None:
            left, right = max(low, left), min(high, right)
            if left <= right:
                events.extend(((left, band, 1), (right + 1, band, -1)))

        top_row, bottom_row = sorted((first, last))
        for left, right, top, bottom in rectangles:
            if top <= bottom_row and top_row <= bottom:
                add_interval(left, right, 0)
            for row, band in ((first, 1), (last, 3)):
                distance = max(top - row, row - bottom, 0)
                for radius in (1, 2):
                    offset = radius - distance
                    if offset >= 0:
                        add_interval(left - offset, right + offset, band + radius - 1)

        active = [0] * 5
        best = None
        previous = low
        # Equally scored middle legs favor the shorter final leg.
        prefer_high = _DIRECTIONS[end.heading][axis] < 0
        for coordinate, changes in groupby(sorted(events), key=itemgetter(0)):
            if previous < coordinate and not active[0]:
                channel, middle = _best_channel(
                    self.centers[axis], previous, coordinate - 1, prefer_high=prefer_high,
                )
                clearance = sum(count > 0 for count in active[1:])
                candidate = (channel, clearance, abs(end.point[axis] - middle), middle)
                if best is None or candidate < best:
                    best = candidate
            for _, band, change in changes:
                active[band] += change
            previous = coordinate
        if best is None:
            return None

        channel, clearance, _, middle = best
        fixed_channel = sum(_best_channel(self.centers[1 - axis], row, row)[0] for row in (first, last))
        bends = ((middle, first), (middle, last)) if axis == 0 else ((first, middle), (last, middle))
        return (length, 2, 2 * channel + fixed_channel, clearance), (start.point, *bends, end.point)
