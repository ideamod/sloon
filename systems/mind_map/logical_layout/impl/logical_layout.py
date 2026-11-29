from bisect import bisect_left
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from systems.mind_map.projection.spec.schema import DisplayForest

from ..spec.api import MindMapLogicalLayoutAPI
from ..spec.schema import ComponentLayout, MindMapLogicalLayout


@dataclass(frozen=True, slots=True)
class _MindMapLogicalLayoutResult:
    layout: MindMapLogicalLayout
    _components: Mapping[int, int]
    _columns: Mapping[int, int]
    _positions: Mapping[int, int]
    _left: Mapping[int, int | None]
    _right: Mapping[int, int | None]
    _up: Mapping[int, int | None]
    _down: Mapping[int, int | None]

    def get_component(self, node_id: int) -> int:
        return self._components[node_id]

    def get_column(self, node_id: int) -> int:
        return self._columns[node_id]

    def get_position(self, node_id: int) -> int:
        return self._positions[node_id]

    def left(self, node_id: int) -> int | None:
        return self._left[node_id]

    def right(self, node_id: int) -> int | None:
        return self._right[node_id]

    def up(self, node_id: int) -> int | None:
        return self._up[node_id]

    def down(self, node_id: int) -> int | None:
        return self._down[node_id]


def _closest_node(
    target_row: int,
    candidate_nodes: list[int],
    candidate_rows: list[int],
) -> int:
    insertion_index = bisect_left(candidate_rows, target_row)
    candidate_indexes = range(
        max(0, insertion_index - 1),
        min(len(candidate_nodes), insertion_index + 1),
    )
    best_index = min(
        candidate_indexes,
        key=lambda index: (
            abs(candidate_rows[index] - target_row),
            candidate_rows[index],
        ),
    )
    return candidate_nodes[best_index]


def calculate_mind_map_layout(forest: DisplayForest) -> MindMapLogicalLayoutAPI:
    if (
        not isinstance(forest, DisplayForest)
        or not isinstance(forest.roots, tuple)
        or not isinstance(forest.children, Mapping)
        or any(type(node) is not int for node in forest.children)
    ):
        raise ValueError("invalid display forest")

    components: list[ComponentLayout] = []
    component_indexes: dict[int, int] = {}
    columns: dict[int, int] = {}
    positions: dict[int, int] = {}
    nodes_by_column: list[list[int]] = []
    rows_by_column: list[list[int]] = []
    row_offset = 0

    for component_index, root in enumerate(forest.roots):
        component_columns: list[list[int]] = []
        component_rows: list[list[int]] = []
        pending = [(root, 0)]
        row = 0
        while pending:
            node, column = pending.pop()
            if type(node) is not int or node in columns or node not in forest.children:
                raise ValueError("display forest must visit each node exactly once")
            children = forest.children[node]
            if not isinstance(children, tuple):
                raise ValueError("display children must be an ordered tuple")

            if column == len(component_columns):
                component_columns.append([])
                component_rows.append([])
            if column == len(nodes_by_column):
                nodes_by_column.append([])
                rows_by_column.append([])
            component_columns[column].append(node)
            component_rows[column].append(row)
            nodes_by_column[column].append(node)
            rows_by_column[column].append(row_offset + row)
            component_indexes[node] = component_index
            columns[node] = column
            positions[node] = row

            # Stop at a leaf to reserve its row before visiting the next
            # sibling. The leftmost branch of a subtree shares its first row.
            if children:
                pending.extend((child, column + 1) for child in reversed(children))
            else:
                row += 1

        component = ComponentLayout(
            tuple(tuple(column) for column in component_columns),
            tuple(tuple(rows) for rows in component_rows),
        )
        components.append(component)
        row_offset += component.row_count

    if len(columns) != len(forest.children):
        raise ValueError("display forest contains unreachable nodes")

    up: dict[int, int | None] = {}
    down: dict[int, int | None] = {}
    left: dict[int, int | None] = {}
    right: dict[int, int | None] = {}
    for column_index, column_nodes in enumerate(nodes_by_column):
        # Every occupied depth has all shallower depths present.
        for index, (node, row) in enumerate(zip(column_nodes, rows_by_column[column_index])):
            up[node] = column_nodes[index - 1] if index else None
            down[node] = column_nodes[index + 1] if index + 1 < len(column_nodes) else None
            left[node] = (
                _closest_node(row, nodes_by_column[column_index - 1], rows_by_column[column_index - 1])
                if column_index else None
            )
            right[node] = (
                _closest_node(row, nodes_by_column[column_index + 1], rows_by_column[column_index + 1])
                if column_index + 1 < len(nodes_by_column) else None
            )

    return _MindMapLogicalLayoutResult(
        layout=MindMapLogicalLayout(tuple(components)),
        _components=MappingProxyType(component_indexes),
        _columns=MappingProxyType(columns),
        _positions=MappingProxyType(positions),
        _left=MappingProxyType(left),
        _right=MappingProxyType(right),
        _up=MappingProxyType(up),
        _down=MappingProxyType(down),
    )
