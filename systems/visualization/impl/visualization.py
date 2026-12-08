"""Textual rendering implementation for the Visualization contract."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Callable, Mapping

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from rich.cells import cell_len, get_character_cell_size, split_graphemes
from textual.app import App, ComposeResult
from textual.color import Color
from textual.containers import ScrollableContainer
from textual.geometry import Region
from textual.strip import Strip
from textual.widget import Widget

from systems.free_layout.edge_routing import EdgeRoute, NodeBounds, Point, route_edges
from systems.free_layout.logical_layout import FreeLogicalLayout, NodeCoordinates, calculate_free_layout
from systems.geometry import calculate_geometry
from systems.geometry.spec.api import GeometryAPI
from systems.geometry.spec.schema import Geometry, Rect, Size
from systems.graph_ui.spec.api import GraphUIAPI
from systems.mind_map.logical_layout import calculate_mind_map_layout
from systems.mind_map.logical_layout.spec.api import MindMapLogicalLayoutAPI
from systems.mind_map.logical_layout.spec.schema import ComponentLayout, MindMapLogicalLayout
from systems.nodes import Nodes
from systems.node_types.spec.api import NodeContext, NodeRender, NodeType
from systems.mind_map.projection import (
    DisplayForest, MindMapProjection, calculate_mind_map_projection, filter_container_graph,
)


_THEME_PATH = Path(__file__).resolve().parents[1] / "config" / "theme.yaml"
_THEME_KEYS = frozenset(("background-color", "text-color-normal", "text-color-selected", "selection-color", "border-color-normal", "border-color-selected", "edge-color", *(f"status-icon-color-{status}" for status in ("none", "progress", "success", "warning", "failure"))))

_NODE_COLOR_KEYS = frozenset(
    f"node-color-{color}"
    for color in ("green", "red", "blue", "white", "gray", "orange", "yellow")
)
_NODE_PALETTE_KEYS = _NODE_COLOR_KEYS | {
    f"{key}-selected" for key in _NODE_COLOR_KEYS
}
_OPTIONAL_THEME_KEYS = _NODE_PALETTE_KEYS | {f"free-{key}" for key in _NODE_PALETTE_KEYS} | {
    "free-node-color-default", "free-selection-color",
}
_COMPACT_TITLE_OFFSET = 3
_COMPACT_TRAILING_WIDTH = 5
_COMPACT_MIN_WIDTH = _COMPACT_TITLE_OFFSET + _COMPACT_TRAILING_WIDTH
_COMPACT_ERROR_STYLE = Style(color="#FFFFFF", bgcolor="#AB253C", bold=True)
_COLLISION_BACKGROUND = "#FF0000"
_COLLISION_FOREGROUND = "#000000"
_COMPACT_STATUS_SYMBOLS = {"progress": "◌", "success": "✓", "warning": "!", "failure": "×"}
_COMPACT_TYPE_SYMBOLS = {
    "agent": "@", "ai-runner": "✦", "cmd": "$", "cmd-session": "#", "cmd-terminal": ">",
    "container": "▣", "copy": "≡", "external_node": "↗", "file": "▤", "link": "∞",
    "prompt_builder": "⊕", "sloon-link-tmux": "⇄", "text": "¶", "void": "·",
}


def _load_theme(path: Path = _THEME_PATH) -> dict[str, str]:
    """Read the deliberately flat YAML theme without another dependency."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ValueError(f"cannot read Visualization theme {path}: {error}") from error
    theme: dict[str, str] = {}
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in line or line[0].isspace():
            raise ValueError(f"invalid Visualization theme line {number}: expected key: '#RRGGBB'")
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        if key not in _THEME_KEYS and key not in _OPTIONAL_THEME_KEYS:
            raise ValueError(f"unknown Visualization theme key {key!r} on line {number}")
        if key in theme:
            raise ValueError(f"duplicate Visualization theme key {key!r} on line {number}")
        if value.startswith(("'", '"')) and value.endswith(value[:1]):
            value = value[1:-1]
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError(f"Visualization theme {key}: expected #RRGGBB, got {value!r}")
        theme[key] = value.upper()
    missing = _THEME_KEYS - theme.keys()
    if missing:
        raise ValueError(f"Visualization theme missing key {sorted(missing)[0]!r}")
    return theme
_LINE_BREAKS = re.compile(r"\r\n|\r|\n")
_TITLE_CONTROLS = re.compile(r"[\x00-\x09\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_TILDE_BORDER = ("~", "│", "┌", "┐", "└", "┘", "~", "~")
_BORDER_GLYPHS = {
    "solid": ("─", "│", "┌", "┐", "└", "┘", "┬", "┴"),
    "dashed": ("╌", "╎", "┌", "┐", "└", "┘", "┬", "┴"),
    "double": ("═", "║", "╔", "╗", "╚", "╝", "╦", "╩"),
    "tilde": _TILDE_BORDER,
    "tilde_error": _TILDE_BORDER,
}
_STATUS_STYLES = frozenset(("none", "progress", "success", "warning", "failure"))


@dataclass(frozen=True, slots=True)
class _Snapshot:
    raw_nodes: tuple[int, ...]
    raw_edges: tuple[tuple[int, int], ...]
    nodes: tuple[int, ...]
    edges: tuple[tuple[int, int], ...]
    forest: DisplayForest | None
    omitted_node_ids: frozenset[int]
    indicator_nodes: frozenset[int]
    selected_node: int | None
    node_width: int
    column_widths: dict[int, int]
    node_widths: dict[int, int]
    node_height: int
    show_node_ids: bool
    titles: Mapping[int, str]
    border_styles: Mapping[int, str]
    type_symbols: Mapping[int, str]
    statuses: Mapping[int, str]
    colors: Mapping[int, str]
    wrapped_titles: Mapping[int, tuple[str, ...]]
    rectangles: Mapping[int, Rect]
    width: int
    height: int
    logical_layout: MindMapLogicalLayoutAPI | FreeLogicalLayout
    free_coordinates: tuple[NodeCoordinates, ...]
    collision_nodes: frozenset[int]
    free_routes: tuple[EdgeRoute, ...]
    canvas: Region


@dataclass(frozen=True, slots=True)
class _ReadState:
    raw_nodes: list[int]
    raw_edges: list[tuple[int, int]]
    nodes: tuple[int, ...]
    projection: MindMapProjection | None
    free_coordinates: tuple[NodeCoordinates, ...]
    collision_nodes: frozenset[int]
    selected_node: int | None
    node_width: int
    column_widths: dict[int, int]
    node_height: int
    show_node_ids: bool
    titles: dict[int, str]
    border_styles: dict[int, str]
    type_symbols: dict[int, str]
    statuses: dict[int, str]
    colors: dict[int, str]


def _validate_dimensions(node_width: object, node_height: object) -> tuple[int, int]:
    if type(node_width) is not int or node_width < 3:
        raise ValueError("node_width must be an integer of at least 3")
    if type(node_height) is not int or node_height < 1:
        raise ValueError("node_height must be an integer of at least 1")
    return node_width, node_height


def _validate_show_node_ids(show_node_ids: object) -> bool:
    if type(show_node_ids) is not bool:
        raise ValueError("show_node_ids must be a boolean")
    return show_node_ids


def _validate_node_ids(node_ids: object) -> list[int]:
    if not isinstance(node_ids, list):
        raise ValueError("nodes must be a list")
    if any(type(node_id) is not int for node_id in node_ids):
        raise ValueError("node IDs must be integers")
    if len(set(node_ids)) != len(node_ids):
        raise ValueError("node IDs must be unique")
    return node_ids


def _validate_edges(edges: object, nodes: list[int]) -> list[tuple[int, int]]:
    if not isinstance(edges, list):
        raise ValueError("edges must be a list")
    known = set(nodes)
    result: list[tuple[int, int]] = []
    for edge in edges:
        if (
            not isinstance(edge, tuple)
            or len(edge) != 2
            or any(type(endpoint) is not int for endpoint in edge)
        ):
            raise ValueError("each edge must be an integer pair")
        if edge[0] not in known or edge[1] not in known:
            raise ValueError("edge endpoint does not exist")
        result.append(edge)
    return result


def _read_properties(nodes: Nodes, node_id: int) -> dict[str, str]:
    properties = nodes.get_all(node_id)
    if not isinstance(properties, dict):
        raise ValueError("node properties must be a dict")
    if any(
        not isinstance(key, str) or not isinstance(value, str)
        for key, value in properties.items()
    ):
        raise ValueError("node properties must contain text keys and values")
    return properties


def _read_presentations(
    node_ids: list[int],
    nodes: Nodes,
    node_type_resolver: Callable[[str], NodeType],
    workspace_path: Path,
    *,
    compact: bool,
) -> tuple[dict[int, str], dict[int, str], dict[int, str], dict[int, str], dict[int, str]]:
    titles: dict[int, str] = {}
    border_styles: dict[int, str] = {}
    type_symbols: dict[int, str] = {}
    statuses: dict[int, str] = {}
    colors: dict[int, str] = {}
    for node_id in node_ids:
        properties = _read_properties(nodes, node_id)
        title = _TITLE_CONTROLS.sub("", properties.get("title", ""))
        status = properties.get("status", "none")
        type_name = properties.get("type", "void")
        try:
            node_type = node_type_resolver(type_name)
        except TypeError as error:
            raise ValueError(f"unable to resolve node type {type_name!r}: {error}") from error
        try:
            presentation = node_type.render(
                NodeContext(
                    node_id=node_id,
                    workspace_path=workspace_path,
                    nodes=nodes,
                )
            )
        except ValueError:
            raise
        except Exception as error:
            raise ValueError("unable to render node type") from error
        if not isinstance(presentation, NodeRender):
            raise ValueError("node type render must return NodeRender")
        if not isinstance(presentation.title, str):
            raise ValueError("node render title must be a string")
        if type(presentation.override_title) is not bool:
            raise ValueError("node render override_title must be a boolean")
        if presentation.border_style not in _BORDER_GLYPHS:
            raise ValueError(
                f"unsupported node border style: {presentation.border_style!r}"
            )
        if presentation.override_title or not title:
            title = _TITLE_CONTROLS.sub("", presentation.title)
        titles[node_id] = title
        border_styles[node_id] = presentation.border_style
        if compact:
            resolved_type = getattr(node_type, "type", "void")
            type_symbols[node_id] = _COMPACT_TYPE_SYMBOLS.get(resolved_type, "·")
        statuses[node_id] = status if status in _STATUS_STYLES else "none"
        colors[node_id] = properties.get("color", "")
    return titles, border_styles, type_symbols, statuses, colors


def _read_free_coordinates(nodes: Nodes, members: list[int]) -> tuple[NodeCoordinates, ...]:
    properties = nodes.get_many(members, ["free_x", "free_y"])
    coordinates = []
    for node in sorted(members):
        try:
            cell = (int(properties[node]["free_x"]), int(properties[node]["free_y"]))
        except (KeyError, ValueError):
            cell = (0, 0)
        coordinates.append(NodeCoordinates(node, *cell))
    return tuple(coordinates)


def _free_representatives(
    coordinates: tuple[NodeCoordinates, ...], selected_node: int | None,
) -> tuple[tuple[int, ...], frozenset[int]]:
    occupants: dict[tuple[int, int], list[int]] = {}
    for node in coordinates:
        occupants.setdefault((node.x, node.y), []).append(node.node_id)
    visible = []
    collisions = set()
    for nodes in occupants.values():
        representative = selected_node if selected_node in nodes else min(nodes)
        visible.append(representative)
        if len(nodes) > 1:
            collisions.add(representative)
    return tuple(sorted(visible)), frozenset(collisions)


def _read_dependency_state(
    nodes: Nodes,
    graph_ui: GraphUIAPI,
    node_type_resolver: Callable[[str], NodeType],
    workspace_path: Path,
) -> _ReadState:
    try:
        raw_nodes = _validate_node_ids(nodes.list_nodes())
        membership = nodes.get_many(raw_nodes, ["type", "container_id"])
        members, _, active_id = filter_container_graph(
            raw_nodes, [], membership, graph_ui.get_active_container_id(),
        )
        layout_id = graph_ui.get_container_layout(active_id)
        projection = None
        free_coordinates = ()
        raw_edges = _validate_edges(nodes.list_edges(), raw_nodes)
        if layout_id == "free":
            free_coordinates = _read_free_coordinates(nodes, members)
        else:
            weights = nodes.get_many(raw_nodes, ["weight", "h_weight"])
            projection = calculate_mind_map_projection(
                raw_nodes, raw_edges, graph_ui.get_collapsed_node_ids(),
                {node: {**membership[node], **weights[node]} for node in raw_nodes},
                active_id,
            )
        selected_node = graph_ui.get_selected_node()
        if projection is None:
            visible_nodes, collision_nodes = _free_representatives(free_coordinates, selected_node)
        else:
            visible_nodes, collision_nodes = projection.nodes, frozenset()
        node_width, node_height = _validate_dimensions(
            graph_ui.get_node_width(),
            graph_ui.get_node_height(),
        )
        if projection is None:
            node_width = max(node_width, _COMPACT_MIN_WIDTH)
        column_widths = graph_ui.get_column_widths(active_id, layout_id)
        show_node_ids = _validate_show_node_ids(graph_ui.get_show_node_ids())
        titles, border_styles, type_symbols, statuses, colors = _read_presentations(
            list(visible_nodes),
            nodes,
            node_type_resolver,
            workspace_path,
            compact=projection is None,
        )
    except ValueError:
        raise
    except Exception as error:
        raise ValueError("unable to read visualization dependencies") from error
    return _ReadState(
        raw_nodes=raw_nodes,
        raw_edges=raw_edges,
        nodes=visible_nodes,
        projection=projection,
        free_coordinates=free_coordinates,
        collision_nodes=collision_nodes,
        selected_node=selected_node,
        node_width=node_width,
        column_widths=column_widths,
        node_height=node_height,
        show_node_ids=show_node_ids,
        titles=titles,
        border_styles=border_styles,
        type_symbols=type_symbols,
        statuses=statuses,
        colors=colors,
    )


def measure_node_sizes(
    node_ids: list[int],
    nodes_api: Nodes,
    node_type_resolver: Callable[[str], NodeType],
    node_width: int = 12,
    node_height: int = 1,
    show_node_ids: bool = True,
) -> dict[int, Size]:
    """Measure the fixed occupied envelope for every supplied node."""
    del node_type_resolver
    nodes = _validate_node_ids(node_ids)
    width, height = _validate_dimensions(node_width, node_height)
    show_ids = _validate_show_node_ids(show_node_ids)
    for node_id in nodes:
        _read_properties(nodes_api, node_id)
    return _fixed_sizes(nodes, width, height, show_ids)


def _fixed_sizes(
    nodes: list[int],
    node_width: int,
    node_height: int,
    show_node_ids: bool,
) -> dict[int, Size]:
    if not nodes:
        return {}
    occupied_width = (
        max(node_width, *(len(str(node)) for node in nodes))
        if show_node_ids
        else node_width
    )
    height_extra = 3 if show_node_ids else 2
    size = Size(occupied_width, node_height + height_extra)
    return {node: size for node in nodes}


def _display_sizes(
    state: _ReadState, node_widths: Mapping[int, int],
) -> tuple[Size, dict[int, Size], int]:
    compact = state.projection is None
    ids = (node.node_id for node in state.free_coordinates) if compact else state.nodes
    id_width = max((len(str(node)) for node in ids), default=0) if compact or state.show_node_ids else 0
    height = state.node_height + (1 if compact else (3 if state.show_node_ids else 2))
    default = Size(max(state.node_width, id_width), height)
    sizes = {node: default for node in state.nodes}
    for node, width in node_widths.items():
        sizes[node] = Size(max(width, id_width), height)
    return default, sizes, id_width


def _layout_nodes(logical_layout: MindMapLogicalLayoutAPI) -> list[int]:
    try:
        layout = logical_layout.layout
    except Exception as error:
        raise ValueError("invalid logical layout") from error
    if not isinstance(layout, MindMapLogicalLayout) or not isinstance(layout.components, tuple):
        raise ValueError("invalid logical layout")
    nodes: list[int] = []
    for component in layout.components:
        if not isinstance(component, ComponentLayout) or not isinstance(
            component.columns, tuple
        ):
            raise ValueError("invalid logical layout")
        for column in component.columns:
            if not isinstance(column, tuple):
                raise ValueError("invalid logical layout")
            nodes.extend(column)
    if any(type(node) is not int for node in nodes) or len(set(nodes)) != len(nodes):
        raise ValueError("invalid logical layout")
    return nodes


def _geometry_state(geometry_api: GeometryAPI) -> Geometry:
    try:
        geometry = geometry_api.geometry
    except Exception as error:
        raise ValueError("invalid geometry") from error
    if not isinstance(geometry, Geometry) or not isinstance(geometry.nodes, Mapping):
        raise ValueError("invalid geometry")
    return geometry


def _validated_rectangles(
    geometry_api: GeometryAPI,
    nodes: list[int],
    sizes: Mapping[int, Size],
) -> tuple[dict[int, Rect], int, int]:
    geometry = _geometry_state(geometry_api)
    if set(geometry.nodes) != set(nodes):
        raise ValueError("geometry must contain exactly the graph nodes")
    rectangles: dict[int, Rect] = {}
    for node_id in nodes:
        rect = geometry.nodes[node_id]
        expected = sizes[node_id]
        if (
            not isinstance(rect, Rect)
            or any(type(v) is not int for v in (rect.x, rect.y, rect.width, rect.height))
            or rect.x < 0
            or rect.y < 0
            or rect.width != expected.width
            or rect.height != expected.height
        ):
            raise ValueError("geometry rectangle has invalid dimensions")
        rectangles[node_id] = rect
    width = max((rect.x + rect.width for rect in rectangles.values()), default=0)
    height = max((rect.y + rect.height for rect in rectangles.values()), default=0)
    if (
        type(geometry.width) is not int
        or type(geometry.height) is not int
        or geometry.width != width
        or geometry.height != height
    ):
        raise ValueError("geometry bounds are invalid")
    return rectangles, width, height


def _fitting_prefix(text: str, cell_width: int, *, compact: bool = False) -> int:
    used = 0
    if compact:
        spans, _ = split_graphemes(text)
        for start, _, width in spans:
            if used + width > cell_width:
                return start
            used += width
        return len(text)
    for index, character in enumerate(text):
        width = get_character_cell_size(character)
        if used + width > cell_width:
            return index
        used += width
    return len(text)


def _pad_cells(text: str, width: int) -> str:
    return text + " " * max(0, width - cell_len(text))


def _wrap_title(title: str, width: int, height: int, *, compact: bool = False) -> tuple[str, ...]:
    if width == 0:
        return ("",) * height
    remaining = _LINE_BREAKS.sub(" ", title)
    rows: list[str] = []
    for _ in range(height):
        if not remaining:
            rows.append(" " * width)
            continue
        fit = _fitting_prefix(remaining, width, compact=compact)
        if fit == len(remaining):
            line, remaining = remaining, ""
        else:
            boundary = fit if remaining[fit].isspace() else -1
            if boundary < 0:
                for index in range(fit - 1, -1, -1):
                    if remaining[index].isspace():
                        boundary = index
                        break
            if boundary > 0:
                line = remaining[:boundary].rstrip()
                remaining = remaining[boundary:].lstrip()
            elif compact and fit == 0:
                spans, _ = split_graphemes(remaining)
                line, remaining = "…", remaining[spans[0][1]:]
            else:
                split = max(1, fit)
                line, remaining = remaining[:split], remaining[split:]
        rows.append(_pad_cells(line, width))
    if remaining and rows:
        visible = rows[-1].rstrip()
        if cell_len(visible) >= width:
            visible = visible[:_fitting_prefix(visible, width - 1, compact=compact)]
        rows[-1] = _pad_cells(visible + "…", width)
    return tuple(rows)


def _route_free_edges(
    rectangles: Mapping[int, Rect], edges: tuple[tuple[int, int], ...],
    node_width: int, node_widths: Mapping[int, int], node_height: int,
) -> tuple[EdgeRoute, ...]:
    if not edges:
        return ()
    bounds = {}
    obstacle_id = min(rectangles) - 1
    for node, rect in rectangles.items():
        right = rect.x + rect.width - 1
        separator_y = rect.y + node_height
        body_width = node_widths.get(node, node_width)
        bounds[node] = NodeBounds(right - body_width + 1, rect.y, right, separator_y - 1)
        # IDs occupy only the right-aligned text cells. Reserve those cells
        # even when hidden so toggling the display can reuse routes.
        id_left = right - len(str(node)) + 1
        bounds[obstacle_id] = NodeBounds(id_left, separator_y, right, separator_y)
        obstacle_id -= 1
    return tuple(route for route in route_edges(bounds, edges) if route.points is not None)


def _canvas_bounds(width: int, height: int, routes: tuple[EdgeRoute, ...]) -> Region:
    left = top = 0
    right, bottom = max(1, width), max(1, height)
    for route in routes:
        for x, y in route.points or ():
            left, top = min(left, x), min(top, y)
            right, bottom = max(right, x + 1), max(bottom, y + 1)
    return Region(left - 2, top - 1, right - left + 4, bottom - top + 2)


def _effective_widths(
    state: _ReadState, logical_layout: MindMapLogicalLayoutAPI | FreeLogicalLayout,
    indicator_nodes: frozenset[int],
) -> tuple[dict[int, int], dict[int, int]]:
    if isinstance(logical_layout, FreeLogicalLayout):
        columns = {
            column: max(width, _COMPACT_MIN_WIDTH)
            for column, width in state.column_widths.items()
        }
        if not columns:
            return {}, {}
        visible = set(state.nodes)
        return columns, {
            node.node_id: columns[node.x]
            for node in state.free_coordinates
            if node.node_id in visible and node.x in columns
        }

    columns = dict(state.column_widths)
    if columns or indicator_nodes:
        for component in logical_layout.layout.components:
            for placement in component.placements:
                if placement.node_id not in indicator_nodes:
                    continue
                column = placement.column
                if column in columns:
                    columns[column] = max(6, columns[column])
                elif state.node_width < 6:
                    raise ValueError("node_width must be at least 6 for a collapsed-node indicator")
    if not columns:
        return {}, {}
    return columns, {
        placement.node_id: columns[placement.column]
        for component in logical_layout.layout.components
        for placement in component.placements
        if placement.column in columns
    }


def _make_snapshot(
    state: _ReadState,
    logical_layout: MindMapLogicalLayoutAPI | FreeLogicalLayout,
    geometry: GeometryAPI | None,
    previous: _Snapshot | None = None,
) -> _Snapshot:
    projection = state.projection
    compact = projection is None
    nodes = list(state.nodes)
    indicator_nodes = projection.collapsed_branch_ids if projection else frozenset()
    selected_node = state.selected_node
    if type(selected_node) is not int and selected_node is not None:
        raise ValueError("selected node must be an integer or None")
    if isinstance(logical_layout, FreeLogicalLayout):
        layout_nodes = [placement.node_id for placement in logical_layout.placements]
        expected = {coordinate.node_id for coordinate in state.free_coordinates}
    else:
        layout_nodes = _layout_nodes(logical_layout)
        expected = set(nodes)
    visible_ids = set(nodes)
    if set(layout_nodes) != expected or len(layout_nodes) != len(expected):
        raise ValueError("layout must contain exactly the graph nodes")
    column_widths, node_widths = _effective_widths(state, logical_layout, indicator_nodes)
    default_size, sizes, id_width = _display_sizes(state, node_widths)
    if geometry is None:
        occupied_widths = {column: max(width, id_width) for column, width in column_widths.items()}
        geometry = _geometry_for_layout(state, logical_layout, sizes, default_size, occupied_widths)
    rectangles, width, height = _validated_rectangles(geometry, nodes, sizes)
    if projection is not None:
        edges = projection.edges
        free_routes = ()
        canvas = Region(0, 0, width, height)
    else:
        edges = tuple(sorted(
            (source, target) for source, target in state.raw_edges
            if source in visible_ids and target in visible_ids
        ))
        if previous is not None and previous.forest is None and (
            previous.edges == edges and previous.rectangles == rectangles
            and previous.node_height == state.node_height
            and (
                (previous.node_width == state.node_width and previous.node_widths == node_widths)
                or all(
                    previous.node_widths.get(node, previous.node_width)
                    == node_widths.get(node, state.node_width)
                    for node in nodes
                )
            )
        ):
            free_routes = previous.free_routes
            canvas = previous.canvas
        else:
            free_routes = _route_free_edges(
                rectangles, edges, state.node_width, node_widths, state.node_height,
            )
            canvas = _canvas_bounds(width, height, free_routes)
    wrapped = {
        node: _wrap_title(
            state.titles[node],
            node_widths.get(node, state.node_width) - (_COMPACT_MIN_WIDTH if compact else (5 if node in indicator_nodes else 2)),
            state.node_height,
            compact=compact,
        )
        for node in nodes
    }
    return _Snapshot(
        tuple(state.raw_nodes),
        tuple(state.raw_edges),
        state.nodes,
        edges,
        projection.visible_forest if projection else None,
        projection.omitted_node_ids if projection else frozenset(),
        indicator_nodes,
        selected_node if selected_node in visible_ids else None,
        state.node_width,
        state.column_widths,
        node_widths,
        state.node_height,
        state.show_node_ids,
        dict(state.titles),
        dict(state.border_styles),
        dict(state.type_symbols),
        dict(state.statuses),
        dict(state.colors),
        wrapped,
        rectangles,
        width,
        height,
        logical_layout,
        state.free_coordinates,
        state.collision_nodes,
        free_routes,
        canvas,
    )


def _edge_character(mask: int) -> str:
    left, right, up, down = 1, 2, 4, 8
    return {
        left | right: "─",
        up | down: "│",
        right | down: "╭",
        left | down: "╮",
        right | up: "╰",
        left | up: "╯",
        left | up | down: "┤",
        right | up | down: "├",
        left | right | up: "┴",
        left | right | down: "┬",
        left | right | up | down: "┼",
    }.get(mask, "─" if mask & 3 else "│")


def _free_edge_characters(routes: tuple[EdgeRoute, ...], region: Region) -> dict[Point, str]:
    masks: dict[Point, int] = {}
    arrows: dict[Point, str] = {}
    left, right, up, down = 1, 2, 4, 8
    for route in routes:
        points = route.points
        if points is None:
            continue
        attachments = {points[0], points[-1]}
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            # Clip each straight segment before walking its cells. Even a
            # very long route only draws as many cells as the viewport shows.
            if y1 == y2 and region.y <= y1 < region.bottom:
                start, end = sorted((x1, x2))
                for x in range(max(start, region.x), min(end + 1, region.right)):
                    cell = (x, y1)
                    if cell not in attachments:
                        mask = (left if x > start else 0) | (right if x < end else 0)
                        masks[cell] = masks.get(cell, 0) | mask
            elif x1 == x2 and region.x <= x1 < region.right:
                start, end = sorted((y1, y2))
                for y in range(max(start, region.y), min(end + 1, region.bottom)):
                    cell = (x1, y)
                    if cell not in attachments:
                        mask = (up if y > start else 0) | (down if y < end else 0)
                        masks[cell] = masks.get(cell, 0) | mask

        (x1, y1), (x2, y2) = points[-2:]
        dx, dy = (x2 > x1) - (x2 < x1), (y2 > y1) - (y2 < y1)
        arrow_cell = (x2 - dx, y2 - dy)
        if arrow_cell not in attachments and region.contains(*arrow_cell):
            arrow = {(-1, 0): "◀", (1, 0): "▶", (0, -1): "▲", (0, 1): "▼"}[dx, dy]
            first = arrows.get(arrow_cell, arrow)
            pair = {first, arrow}
            if pair == {"◀", "▶"}:
                arrows[arrow_cell] = "↔"
            elif pair == {"▲", "▼"}:
                arrows[arrow_cell] = "↕"
            else:
                arrows[arrow_cell] = first

    return {cell: _edge_character(mask) for cell, mask in masks.items()} | arrows


def _render_snapshot(
    snapshot: _Snapshot,
    theme: Mapping[str, str] | None = None,
    *,
    crop: Region | None = None,
) -> tuple[Text, int, int]:
    theme = _load_theme() if theme is None else theme
    normal_background = theme["background-color"]
    edge_style = Style(color=theme["edge-color"], bgcolor=normal_background)
    canvas = snapshot.canvas
    compact = snapshot.forest is None
    if crop is None:
        region = Region(canvas.x, canvas.y, max(1, canvas.width), max(1, canvas.height))
    else:
        region = Region(canvas.x + crop.x, canvas.y + crop.y, crop.width, crop.height)
    width, height = region.width, region.height
    cells = [[" " for _ in range(width)] for _ in range(height)]
    styles: list[list[Style | None]] = [[None for _ in range(width)] for _ in range(height)]
    occupied = {
        (x, y)
        for rect in snapshot.rectangles.values()
        for y in range(rect.y, rect.y + rect.height)
        for x in range(rect.x, rect.x + rect.width)
    } if snapshot.forest is not None and snapshot.edges else set()
    masks: dict[tuple[int, int], int] = {}
    arrows: dict[tuple[int, int], str] = {}
    left, right, up, down = 1, 2, 4, 8

    def connect(first: tuple[int, int], second: tuple[int, int]) -> None:
        if first in occupied or second in occupied:
            return
        x1, y1 = first
        x2, y2 = second
        if x2 == x1 + 1:
            masks[first] = masks.get(first, 0) | right
            masks[second] = masks.get(second, 0) | left
        elif x2 == x1 - 1:
            masks[first] = masks.get(first, 0) | left
            masks[second] = masks.get(second, 0) | right
        elif y2 == y1 + 1:
            masks[first] = masks.get(first, 0) | down
            masks[second] = masks.get(second, 0) | up
        elif y2 == y1 - 1:
            masks[first] = masks.get(first, 0) | up
            masks[second] = masks.get(second, 0) | down

    def path(points: list[tuple[int, int]]) -> None:
        for start, end in zip(points, points[1:]):
            x, y = start
            dx, dy = (end[0] > x) - (end[0] < x), (end[1] > y) - (end[1] < y)
            while (x, y) != end:
                following = (x + dx, y + dy)
                connect((x, y), following)
                x, y = following

    visible_edges = set(snapshot.edges)
    port_y_offset = 1 + (snapshot.node_height - 1) // 2
    branches_by_parent = snapshot.forest.children.items() if snapshot.forest is not None else ()
    for parent, children in branches_by_parent:
        if not children:
            continue
        parent_rect = snapshot.rectangles[parent]
        start_x = parent_rect.x + parent_rect.width
        parent_y = parent_rect.y + port_y_offset
        branches: list[tuple[int, int, str]] = []
        for child in children:
            child_rect = snapshot.rectangles[child]
            arrow_x = child_rect.x - 1
            if arrow_x >= start_x:
                arrow = "▶" if (parent, child) in visible_edges else "◀"
                branches.append((arrow_x, child_rect.y + port_y_offset, arrow))
        if not branches:
            continue

        # Branches into adjacent columns share one vertical trunk. Their
        # arrows stay on the separate child arms so mixed directions are clear.
        trunk_x = min(start_x + 1, min(arrow_x for arrow_x, _, _ in branches))
        rows = [parent_y, *(y for _, y, _ in branches)]
        path([(start_x, parent_y), (trunk_x, parent_y)])
        path([(trunk_x, min(rows)), (trunk_x, max(rows))])
        for arrow_x, y, arrow in branches:
            path([(trunk_x, y), (arrow_x, y)])
            arrows[(arrow_x, y)] = arrow

    for (x, y), mask in masks.items():
        if 0 <= x < width and 0 <= y < height and (x, y) not in occupied:
            cells[y][x], styles[y][x] = _edge_character(mask), edge_style
    for (x, y), arrow in arrows.items():
        if 0 <= x < width and 0 <= y < height and (x, y) not in occupied:
            cells[y][x], styles[y][x] = arrow, edge_style
    for (x, y), character in _free_edge_characters(snapshot.free_routes, region).items():
        column, row = x - region.x, y - region.y
        cells[row][column], styles[row][column] = character, edge_style

    def put(x: int, y: int, value: str, style: Style) -> None:
        y -= region.y
        if not 0 <= y < height:
            return
        start = x - region.x
        cursor = start
        if compact:
            spans, _ = split_graphemes(value)
            glyphs = ((value[first:last], span_width) for first, last, span_width in spans)
        else:
            glyphs = ((character, get_character_cell_size(character)) for character in value)
        for character, cell_width in glyphs:
            if cell_width == 0:
                if cursor > start and 0 < cursor <= width:
                    cells[y][cursor - 1] += character
                continue
            if cursor < 0:
                cursor += cell_width
                continue
            if cursor + cell_width > width:
                break
            cells[y][cursor], styles[y][cursor] = character, style
            for extra in range(1, cell_width):
                cells[y][cursor + extra], styles[y][cursor + extra] = "", style
            cursor += cell_width

    for node in snapshot.nodes:
        rect = snapshot.rectangles[node]
        if crop is not None and not region.overlaps(Region(rect.x, rect.y, rect.width, rect.height)):
            continue
        node_width = snapshot.node_widths.get(node, snapshot.node_width)
        main_x, main_y = rect.x + rect.width - node_width, rect.y
        selected = node == snapshot.selected_node
        foreground = theme["text-color-selected" if selected else "text-color-normal"]
        color_key = f"node-color-{snapshot.colors[node]}"
        if compact:
            background = theme.get("free-selection-color", theme["selection-color"]) if selected else (
                theme.get("free-node-color-default", normal_background)
            )
            if color_key in _NODE_COLOR_KEYS:
                key = f"free-{color_key}-selected" if selected else f"free-{color_key}"
                background = theme.get(key, background)
            colliding = node in snapshot.collision_nodes
            body_foreground = _COLLISION_FOREGROUND if colliding else foreground
            if colliding:
                background = _COLLISION_BACKGROUND
            style = Style(color=body_foreground, bgcolor=background, bold=selected)
            text_style = style + Style(underline=True) if colliding and selected else style
            symbol_color = Color.parse(body_foreground).blend(Color.parse(background), 0.12).hex
            for index, row in enumerate(snapshot.wrapped_titles[node]):
                y = main_y + index
                put(main_x, y, " " * node_width, style)
                put(main_x + _COMPACT_TITLE_OFFSET, y, row, text_style)
            put(main_x + 1, main_y, snapshot.type_symbols[node], text_style + Style(color=symbol_color))

            error_x = main_x + node_width - _COMPACT_TRAILING_WIDTH
            if snapshot.border_styles[node] == "tilde_error":
                error_style = text_style + Style(bold=True) if colliding else _COMPACT_ERROR_STYLE
                put(error_x, main_y, "×", error_style)
            status = snapshot.statuses[node]
            if status in _COMPACT_STATUS_SYMBOLS:
                status_style = text_style if colliding else style + Style(color=theme[f"status-icon-color-{status}"])
                put(error_x + 1, main_y, _COMPACT_STATUS_SYMBOLS[status], status_style)
            if snapshot.show_node_ids:
                node_text = str(node)
                id_style = Style(color=foreground, bgcolor=normal_background, bold=selected)
                put(rect.x + rect.width - len(node_text), main_y + snapshot.node_height, node_text, id_style)
            continue

        background = theme["selection-color"] if selected else normal_background
        border_color = theme["border-color-selected" if selected else "border-color-normal"]
        if color_key in _NODE_COLOR_KEYS:
            if selected:
                color_key += "-selected"
            border_color = theme.get(color_key, border_color)
        style = Style(color=foreground, bgcolor=background, bold=selected)
        node_border = snapshot.border_styles[node]
        tilde = node_border in ("tilde", "tilde_error")
        error_border = node_border == "tilde_error"
        omitted = not tilde and node in snapshot.omitted_node_ids
        if omitted or error_border:
            border_color = "#FF0000"
        border_style = Style(color=border_color, bgcolor=background, bold=selected or error_border)
        (
            horizontal, vertical, top_left, top_right, bottom_left, bottom_right,
            top_junction, bottom_junction,
        ) = ("o",) * 8 if omitted else _BORDER_GLYPHS[node_border]
        if node in snapshot.indicator_nodes:
            title_width = node_width - 5
            put(
                main_x,
                main_y,
                top_left + horizontal * title_width + top_junction + horizontal * 2 + top_right,
                border_style,
            )
            for index, row in enumerate(snapshot.wrapped_titles[node]):
                y = main_y + 1 + index
                put(main_x, y, vertical, border_style)
                put(main_x + 1, y, row, style)
                separator_x = main_x + node_width - 4
                put(separator_x, y, vertical, border_style)
                put(separator_x + 1, y, "+".center(2), style)
                put(main_x + node_width - 1, y, vertical, border_style)
            put(
                main_x,
                main_y + snapshot.node_height + 1,
                bottom_left + horizontal * title_width + bottom_junction + horizontal * 2 + bottom_right,
                border_style,
            )
        else:
            put(
                main_x,
                main_y,
                top_left + horizontal * (node_width - 2) + top_right,
                border_style,
            )
            for index, row in enumerate(snapshot.wrapped_titles[node]):
                y = main_y + 1 + index
                put(main_x, y, vertical, border_style)
                put(main_x + 1, y, row, style)
                put(main_x + node_width - 1, y, vertical, border_style)
            put(
                main_x,
                main_y + snapshot.node_height + 1,
                bottom_left + horizontal * (node_width - 2) + bottom_right,
                border_style,
            )
        if not omitted and not tilde:
            indicator_style = Style(color=theme[f"status-icon-color-{snapshot.statuses[node]}"], bgcolor=background, bold=selected)
            put(main_x, main_y, "■", indicator_style)
        if snapshot.show_node_ids:
            node_text = str(node)
            put(rect.x + rect.width - len(node_text), main_y + snapshot.node_height + 2, node_text, style)

    rendered = Text(style=Style(bgcolor=normal_background))
    for y, row in enumerate(cells):
        for x, character in enumerate(row):
            if character:
                rendered.append(character, style=styles[y][x])
        if y + 1 < height:
            rendered.append("\n")
    return rendered, width, height


class _GraphCanvas(Widget):
    def __init__(self, snapshot: _Snapshot, theme: Mapping[str, str] | None = None) -> None:
        super().__init__()
        self._snapshot = snapshot
        self._theme = _load_theme() if theme is None else theme
        self._apply_size()

    def _apply_size(self) -> None:
        self.styles.width = max(1, self._snapshot.canvas.width)
        self.styles.height = max(1, self._snapshot.canvas.height)

    def update_snapshot(self, snapshot: _Snapshot) -> None:
        self._snapshot = snapshot
        self._apply_size()
        self.refresh(layout=True)

    def render(self) -> Text:
        return _render_snapshot(self._snapshot, self._theme)[0]

    def render_lines(self, crop: Region) -> list[Strip]:
        if self._snapshot.forest is not None:
            return super().render_lines(crop)
        text, width, _ = _render_snapshot(self._snapshot, self._theme, crop=crop)
        return [Strip(line, width) for line in Segment.split_lines(text.render(self.app.console))]


class GraphViewport(ScrollableContainer, can_focus=False, can_focus_children=False):
    DEFAULT_CSS = """
    GraphViewport { width: 1fr; height: 100%; overflow: auto; }
    _GraphCanvas { padding: 0; margin: 0; background: transparent; }
    """

    def __init__(
        self,
        snapshot: _Snapshot,
        read_snapshot: Callable[[], _Snapshot],
        theme: Mapping[str, str],
        *,
        scroll_position: tuple[float, float] | None = None,
        reveal_on_resize: bool = True,
    ) -> None:
        self._canvas = _GraphCanvas(snapshot, theme)
        super().__init__(self._canvas, id="graph-viewport")
        self._read_snapshot = read_snapshot
        self._reveal_on_resize = reveal_on_resize
        self._pending_scroll: tuple[tuple[float, float], bool] | None = (
            scroll_position or (0, 0), scroll_position is None,
        )
        self._restored_scroll: tuple[float, float] | None = None
        self.background_color = theme["background-color"]
        self.styles.background = self.background_color
        self._canvas.styles.background = self.background_color

    @property
    def scroll_position(self) -> tuple[float, float]:
        if self._pending_scroll is not None:
            return self._pending_scroll[0]
        visible = self.scroll_x, self.scroll_y
        if self._restored_scroll is not None:
            x, y = self._restored_scroll
            if visible == (min(x, self.max_scroll_x), min(y, self.max_scroll_y)):
                return self._restored_scroll
            self._restored_scroll = None
        return visible

    def restore_scroll_position(self, position: tuple[float, float]) -> None:
        self._pending_scroll = (position, False)
        self.call_after_refresh(self._restore_view_scroll)

    def on_mount(self) -> None:
        self.call_after_refresh(self._restore_view_scroll)

    def on_resize(self) -> None:
        if self._reveal_on_resize and self._pending_scroll is None:
            self.call_after_refresh(self._scroll_selected)

    def _show_view(
        self,
        snapshot: _Snapshot,
        read_snapshot: Callable[[], _Snapshot],
        scroll_position: tuple[float, float] | None,
        reveal_on_resize: bool,
    ) -> None:
        self._read_snapshot = read_snapshot
        self._reveal_on_resize = reveal_on_resize
        self._pending_scroll = (scroll_position or (0, 0), scroll_position is None)
        if snapshot != self._canvas._snapshot:
            self._canvas.update_snapshot(snapshot)
        self.call_after_refresh(self._restore_view_scroll)

    def _restore_view_scroll(self) -> None:
        if self._pending_scroll is None:
            return
        position, reveal_selection = self._pending_scroll
        self._pending_scroll = None
        self._restored_scroll = None if reveal_selection else position
        self.scroll_to(*position, animate=False, force=True, immediate=True)
        if reveal_selection:
            self._scroll_selected()

    def refresh_graph(self, *, reveal_selection: bool = True) -> bool:
        try:
            snapshot = self._read_snapshot()
        except Exception:
            return False
        if snapshot != self._canvas._snapshot:
            self._canvas.update_snapshot(snapshot)
            if reveal_selection:
                self._restored_scroll = None
                self.call_after_refresh(self._scroll_selected)
        return True

    def _scroll_selected(self) -> None:
        snapshot = self._canvas._snapshot
        if snapshot.selected_node is None:
            return
        rect = snapshot.rectangles[snapshot.selected_node]
        bounds = snapshot.canvas
        self.scroll_to_region(
            Region(rect.x - bounds.x, rect.y - bounds.y, rect.width, rect.height),
            animate=False,
            force=True,
            immediate=True,
        )


class _VisualizationApp(App[None]):
    CSS = "Screen { overflow: hidden; }"

    def __init__(self, snapshot: _Snapshot, poll_snapshot: Callable[[], _Snapshot], theme: Mapping[str, str] | None = None) -> None:
        super().__init__()
        self._viewport = GraphViewport(snapshot, poll_snapshot, _load_theme() if theme is None else theme)

    def compose(self) -> ComposeResult:
        yield self._viewport

    def on_mount(self) -> None:
        self.screen.styles.background = self._viewport.background_color
        self.set_interval(0.1, self._poll)
        self.call_after_refresh(self._viewport._scroll_selected)

    def _poll(self) -> None:
        self._viewport.refresh_graph()


@dataclass(frozen=True, slots=True)
class _StaticGeometry:
    geometry: Geometry

    def get_rect(self, node_id: int) -> Rect:
        return self.geometry.nodes[node_id]


def _calculate_layout(state: _ReadState) -> MindMapLogicalLayoutAPI | FreeLogicalLayout:
    if state.projection is None:
        return calculate_free_layout(state.free_coordinates)
    return calculate_mind_map_layout(state.projection.visible_forest)


def _geometry_for_layout(
    state: _ReadState, logical_layout: MindMapLogicalLayoutAPI | FreeLogicalLayout,
    sizes: dict[int, Size], default: Size, column_widths: dict[int, int],
) -> GeometryAPI:
    if isinstance(logical_layout, FreeLogicalLayout):
        offsets: dict[int, int] = {}
        if column_widths and state.free_coordinates:
            first = min(node.x for node in state.free_coordinates)
            last = max(node.x for node in state.free_coordinates)
            columns = {placement.column for placement in logical_layout.placements}
            columns.update(column - first for column in column_widths if first <= column <= last)
            preceding_delta = 0
            for column in sorted(columns):
                offsets[column] = preceding_delta
                preceding_delta += column_widths.get(first + column, default.width) - default.width

        rectangles = {}
        for placement in logical_layout.placements:
            if placement.node_id not in sizes:
                continue
            size = sizes[placement.node_id]
            x = placement.column * (default.width + 4) + offsets.get(placement.column, 0)
            rectangles[placement.node_id] = Rect(
                x, placement.row * size.height, size.width, size.height,
            )
        width = max((rect.x + rect.width for rect in rectangles.values()), default=0)
        height = max((rect.y + rect.height for rect in rectangles.values()), default=0)
        return _StaticGeometry(Geometry(rectangles, width, height))

    return calculate_geometry(
        logical_layout.layout, sizes, node_width=default.width, column_widths=column_widths,
    )


class _Visualization:
    def __init__(
        self,
        nodes: Nodes,
        graph_ui: GraphUIAPI,
        node_type_resolver: Callable[[str], NodeType],
        workspace_path: Path,
        snapshot: _Snapshot,
        theme: Mapping[str, str],
    ) -> None:
        self._nodes = nodes
        self._graph_ui = graph_ui
        self._node_type_resolver = node_type_resolver
        self._workspace_path = workspace_path
        self._snapshot = snapshot
        self._theme = theme

    def create_viewport(
        self, *, viewport: GraphViewport | None = None,
        scroll_position: tuple[float, float] | None = None,
        reveal_on_resize: bool = True,
    ) -> GraphViewport:
        if viewport is not None:
            viewport._show_view(
                self._snapshot, self._read_snapshot, scroll_position, reveal_on_resize,
            )
            return viewport
        return GraphViewport(
            self._snapshot, self._read_snapshot, self._theme,
            scroll_position=scroll_position, reveal_on_resize=reveal_on_resize,
        )

    def run(self) -> None:
        _VisualizationApp(self._snapshot, self._read_snapshot, self._theme).run()

    def _read_state(self) -> _ReadState:
        return _read_dependency_state(
            self._nodes,
            self._graph_ui,
            self._node_type_resolver,
            self._workspace_path,
        )

    def refresh(self, logical_layout: MindMapLogicalLayoutAPI | None = None, geometry: GeometryAPI | None = None) -> None:
        if (logical_layout is None) != (geometry is None):
            raise ValueError("logical_layout and geometry must be supplied together")
        self._refresh(self._read_state(), logical_layout, geometry)

    def _refresh(
        self,
        state: _ReadState,
        logical_layout: MindMapLogicalLayoutAPI | FreeLogicalLayout | None = None,
        geometry: GeometryAPI | None = None,
        *,
        allow_topology_change: bool = False,
    ) -> None:
        previous = self._snapshot
        topology_changed = (
            tuple(state.raw_nodes) != previous.raw_nodes
            or tuple(state.raw_edges) != previous.raw_edges
        )
        forest = state.projection.visible_forest if state.projection is not None else None
        if forest is None or logical_layout is None:
            staying_in_mind_map = forest is not None and previous.forest is not None
            if staying_in_mind_map and topology_changed and not allow_topology_change:
                raise ValueError("graph topology changed without updated placement")
            placement_changed = (
                forest != previous.forest or state.free_coordinates != previous.free_coordinates
                or (staying_in_mind_map and topology_changed)
            )
            logical_layout = _calculate_layout(state) if placement_changed else previous.logical_layout
            if placement_changed or (
                state.node_width != previous.node_width
                or state.column_widths != previous.column_widths
                or state.node_height != previous.node_height
                or (forest is None and state.nodes != previous.nodes)
                or (forest is not None and state.show_node_ids != previous.show_node_ids)
            ):
                geometry = None
            else:
                geometry = _StaticGeometry(
                    Geometry(dict(previous.rectangles), previous.width, previous.height)
                )

        self._snapshot = _make_snapshot(state, logical_layout, geometry, previous)

    def _read_snapshot(self) -> _Snapshot:
        self._refresh(self._read_state(), allow_topology_change=True)
        return self._snapshot

    def _poll_snapshot(self) -> _Snapshot:
        try:
            return self._read_snapshot()
        except Exception:
            pass
        return self._snapshot


def open_visualization(
    nodes_api: Nodes,
    graph_ui: GraphUIAPI,
    node_type_resolver: Callable[[str], NodeType],
    logical_layout: MindMapLogicalLayoutAPI | None = None,
    geometry: GeometryAPI | None = None,
    *,
    workspace_path: Path,
) -> _Visualization:
    """Create a viewer over application-owned graph and placement APIs."""
    if (logical_layout is None) != (geometry is None):
        raise ValueError("logical_layout and geometry must be supplied together")
    theme = _load_theme()
    try:
        state = _read_dependency_state(
            nodes_api,
            graph_ui,
            node_type_resolver,
            workspace_path,
        )
        if state.projection is None or logical_layout is None:
            placement = _calculate_layout(state)
            geometry = None
        else:
            placement = logical_layout
        snapshot = _make_snapshot(state, placement, geometry)
    except ValueError:
        raise
    except Exception as error:
        raise ValueError("invalid visualization dependencies") from error
    return _Visualization(nodes_api, graph_ui, node_type_resolver, workspace_path, snapshot, theme)
