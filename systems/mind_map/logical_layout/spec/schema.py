from dataclasses import dataclass, field


@dataclass(frozen=True)
class NodePlacement:
    """A node's explicit position within its component.

    The column index is global and the row index is component-local.
    Both are zero-based.
    """

    node_id: int
    column: int
    row: int


@dataclass(frozen=True)
class ComponentLayout:
    """Logical placement for one component.

    Column indices are global. Empty columns are preserved.
    Node IDs within each column are ordered top to bottom.
    Row indices parallel the node IDs in columns and increase strictly within
    each column. Mind Map Logical Layout materializes consecutive rows starting at zero
    for a component constructed with only columns.
    Placements give consumers explicit node positions. Row count includes
    unoccupied rows through the last occupied row, or is zero for no nodes.
    Invalid column or row data raises ValueError at construction.
    """

    columns: tuple[tuple[int, ...], ...]
    row_indices: tuple[tuple[int, ...], ...] | None = None
    placements: tuple[NodePlacement, ...] = field(init=False, repr=False, compare=False)
    row_count: int = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.columns, tuple) or any(
            not isinstance(column, tuple) for column in self.columns
        ):
            raise ValueError("component columns must be tuples")

        rows = self.row_indices
        if rows is None:
            rows = tuple(tuple(range(len(column))) for column in self.columns)
        if not isinstance(rows, tuple) or len(rows) != len(self.columns):
            raise ValueError("row indices must match the component columns")

        placements: list[NodePlacement] = []
        row_count = 0
        for column, (nodes, column_rows) in enumerate(zip(self.columns, rows)):
            if not isinstance(column_rows, tuple) or len(column_rows) != len(nodes):
                raise ValueError("row indices must match the nodes in each column")
            previous_row = -1
            for node_id, row in zip(nodes, column_rows):
                if type(node_id) is not int:
                    raise ValueError("node IDs must be integers")
                if type(row) is not int or row <= previous_row:
                    raise ValueError("column rows must be increasing non-negative integers")
                placements.append(NodePlacement(node_id, column, row))
                previous_row = row
            row_count = max(row_count, previous_row + 1)

        object.__setattr__(self, "row_indices", rows)
        object.__setattr__(self, "placements", tuple(placements))
        object.__setattr__(self, "row_count", row_count)


@dataclass(frozen=True)
class MindMapLogicalLayout:
    """Logical arrangement of a visible display forest.

    Components are ordered top to bottom.
    Columns are ordered left to right, starting at zero.
    Occupied columns are given as sorted, unique global indices. Node IDs
    are the complete set of placed nodes. Invalid components or repeated
    node IDs raise ValueError at construction.
    """

    components: tuple[ComponentLayout, ...]
    occupied_columns: tuple[int, ...] = field(init=False, repr=False, compare=False)
    node_ids: frozenset[int] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.components, tuple):
            raise ValueError("layout components must be a tuple")

        nodes: set[int] = set()
        columns: set[int] = set()
        for component in self.components:
            if not isinstance(component, ComponentLayout):
                raise ValueError("layout components must be ComponentLayout values")
            for placement in component.placements:
                if placement.node_id in nodes:
                    raise ValueError("each node must occur exactly once")
                nodes.add(placement.node_id)
                columns.add(placement.column)

        object.__setattr__(self, "occupied_columns", tuple(sorted(columns)))
        object.__setattr__(self, "node_ids", frozenset(nodes))
