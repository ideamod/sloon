from collections.abc import Mapping
from typing import Protocol

from systems.mind_map.logical_layout.spec.schema import MindMapLogicalLayout
from .schema import Geometry, Size, Rect


class GeometryAPI(Protocol):
    @property
    def geometry(self) -> Geometry:
        """Return the calculated geometry snapshot."""
        ...

    def get_rect(self, node_id: int) -> Rect:
        """Return the rectangle of a node.

        Raise KeyError if the node does not exist.
        """
        ...


def calculate_geometry(
    layout: MindMapLogicalLayout,
    sizes: dict[int, Size],
    column_gap: int = 4,
    row_gap: int = 0,
    component_gap: int = 1,
    node_width: int = 12,
    *,
    column_widths: Mapping[int, int] | None = None,
) -> GeometryAPI:
    """Calculate physical geometry from a logical layout.

    Rules:
        - Translate the explicit node positions, occupied global columns,
          component order, and component row counts supplied by MindMapLogicalLayout.
        - All coordinates and dimensions are non-negative integers.
        - Every node must have a Size with positive width and height.
        - Reject missing or extra node sizes.
        - Each column uses its supplied occupied width or the configured
          node_width (default 12). All rectangles in the column use that
          width. Earlier occupied column widths contribute to its X position.
          Supplied Size widths are validated and do not determine placement.
        - All components share the same column X positions.
        - Within each component, nodes in the same logical row in
          different columns share the same Y coordinate.
        - Row height is the maximum node height at that logical row
          across all columns of the component.
        - Unoccupied rows and columns contribute zero height or width.
          Spacing applies at each logical row or column boundary between
          occupied positions. Leading unoccupied rows also contribute row_gap.
        - Components are stacked vertically in the supplied component order,
          using the physical height of each component and component_gap.
        - Apply column_gap between columns, row_gap between rows,
          and component_gap between components. Defaults are 4 horizontal
          cells, zero unused rows within a component, and one empty row
          between separate components.
        - The first occupied column starts at X = 0.
        - The first component starts at Y = 0.
        - Rectangles must not overlap.
        - Geometry width and height describe the bounding area
          occupied by the nodes, excluding trailing gaps.
        - Empty layouts produce empty geometry with width=0,
          height=0.

    Validation:
        - The layout must be a MindMapLogicalLayout snapshot. Mind Map Logical Layout validates
          node placement and component structure when constructing the snapshot.
        - Gaps must be non-negative integers.
        - node_width must be an integer of at least 3.
        - Column width overrides map integer columns to integers of at least 3.
        - Sizes must contain exactly the nodes in the layout.
        - Every size must have positive integer dimensions.
        - Invalid input raises ValueError.

    Scope:
        - No edge routing.
        - No ports.
        - No rendering.
        - No knowledge of node types.
        - No dependencies on SQLite or UI frameworks.

    Returns:
        An immutable geometry snapshot with node rectangle lookups.
    """
    ...
