from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, cast

from systems.mind_map.logical_layout.spec.schema import MindMapLogicalLayout

from ..spec.api import GeometryAPI
from ..spec.schema import NODE_WIDTH, Geometry, Rect, Size


@dataclass(frozen=True, slots=True)
class _GeometryResult:
    geometry: Geometry

    def get_rect(self, node_id: int) -> Rect:
        return self.geometry.nodes[node_id]


def _validate_gap(name: str, value: int) -> None:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


def _validate_sizes(nodes: frozenset[int], sizes: dict[int, Size]) -> None:
    if not isinstance(sizes, dict):
        raise ValueError("sizes must be a dictionary")
    if any(type(node_id) is not int for node_id in sizes):
        raise ValueError("size keys must be integer node IDs")
    if sizes.keys() != nodes:
        raise ValueError("sizes must contain exactly the layout nodes")
    for size in sizes.values():
        if not isinstance(size, Size):
            raise ValueError("every node size must be a Size")
        if (
            type(size.width) is not int
            or type(size.height) is not int
            or size.width <= 0
            or size.height <= 0
        ):
            raise ValueError("size dimensions must be positive integers")


def calculate_geometry(
    layout: MindMapLogicalLayout,
    sizes: dict[int, Size],
    column_gap: int = 4,
    row_gap: int = 0,
    component_gap: int = 1,
    node_width: int = NODE_WIDTH,
    *,
    column_widths: Mapping[int, int] | None = None,
) -> GeometryAPI:
    _validate_gap("column_gap", column_gap)
    _validate_gap("row_gap", row_gap)
    _validate_gap("component_gap", component_gap)
    if type(node_width) is not int or node_width < 3:
        raise ValueError("node_width must be an integer of at least 3")
    if not isinstance(layout, MindMapLogicalLayout):
        raise ValueError("layout must be a MindMapLogicalLayout")
    _validate_sizes(layout.node_ids, sizes)

    if column_widths is None:
        column_widths = {}
    if not isinstance(column_widths, Mapping) or any(
        type(column) is not int or type(width) is not int or width < 3
        for column, width in column_widths.items()
    ):
        raise ValueError("column_widths must map integer columns to widths of at least 3")

    column_x: dict[int, int] = {}
    first_column = next(iter(layout.occupied_columns), 0)
    preceding_width = 0
    for column in layout.occupied_columns:
        column_x[column] = preceding_width + (column - first_column) * column_gap
        preceding_width += column_widths.get(column, node_width)

    rectangles: dict[int, Rect] = {}
    component_y = 0
    for component in layout.components:
        row_heights: dict[int, int] = {}
        for placement in component.placements:
            row = placement.row
            row_heights[row] = max(row_heights.get(row, 0), sizes[placement.node_id].height)

        row_y: dict[int, int] = {}
        preceding_height = 0
        for row in sorted(row_heights):
            row_y[row] = component_y + preceding_height + row * row_gap
            preceding_height += row_heights[row]

        for placement in component.placements:
            rectangles[placement.node_id] = Rect(
                x=column_x[placement.column],
                y=row_y[placement.row],
                width=column_widths.get(placement.column, node_width),
                height=sizes[placement.node_id].height,
            )

        component_height = preceding_height + max(0, component.row_count - 1) * row_gap
        component_y += component_height + component_gap

    width = max((rect.x + rect.width for rect in rectangles.values()), default=0)
    height = max((rect.y + rect.height for rect in rectangles.values()), default=0)
    immutable_nodes: Mapping[int, Rect] = MappingProxyType(rectangles)
    geometry = Geometry(
        nodes=cast(dict[int, Rect], immutable_nodes),
        width=width,
        height=height,
    )
    return _GeometryResult(geometry)
