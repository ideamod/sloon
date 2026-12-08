"""Graph control implementation."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from systems import sessions
from systems.graph_ui.spec.api import GraphUIAPI
from systems.mind_map.logical_layout import calculate_mind_map_layout
from systems.nodes import NodeNotFoundError, Nodes, NodesError
from systems.node_types import delegated_execution_node
from systems.node_types.spec.api import NodeContext, NodeType
from systems.mind_map.projection import (
    MindMapProjection,
    calculate_reveal_plan,
    calculate_mind_map_projection,
    filter_container_graph,
)

from ..spec.api import NODE_COLORS, ControlAPI, Direction, NodeInfo, TitleSearchResult
from .clipboard import _Fragment, collect_fragment, decode_fragment, encode_fragment

_PROPERTY_DEFAULTS = {
    "type": "void",
    "title": "",
    "param": "",
    "status": "none",
    "note": "",
    "tags": "",
    "weight": "0",
    "h_weight": "0",
}

_DIRECTION_DELTAS = {
    Direction.LEFT: (-1, 0),
    Direction.RIGHT: (1, 0),
    Direction.UP: (0, -1),
    Direction.DOWN: (0, 1),
}


def _effective_properties(properties: dict[str, str]) -> dict[str, str]:
    return {**_PROPERTY_DEFAULTS, **properties}


def _weight(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        return 0


def _free_cell(properties: dict[str, str]) -> tuple[int, int] | None:
    try:
        return int(properties["free_x"]), int(properties["free_y"])
    except (KeyError, ValueError):
        return None


def _nearest_free_row(row: int, is_occupied: Callable[[int], bool]) -> int:
    candidate = row
    distance = 0
    while is_occupied(candidate):
        distance += 1
        candidate = row + distance
        if is_occupied(candidate):
            candidate = row - distance
    return candidate


def _mind_map_cells(
    members: list[int], edges: list[tuple[int, int]], properties: dict[int, dict[str, str]],
) -> dict[int, tuple[int, int]]:
    weights = {
        node: {key: values[key] for key in ("weight", "h_weight") if key in values}
        for node, values in properties.items()
    }
    projection = calculate_mind_map_projection(members, edges, set(), weights)
    layout = calculate_mind_map_layout(projection.forest).layout
    cells = {}
    row_offset = 0
    for component in layout.components:
        for placement in component.placements:
            cells[placement.node_id] = (placement.column, row_offset + placement.row)
        row_offset += component.row_count
    return cells


def _nearest_unoccupied_cell(
    column: int, row: int, occupied: set[tuple[int, int]],
) -> tuple[int, int]:
    distance = 0
    while True:
        for candidate_row in range(row - distance, row + distance + 1):
            column_offset = distance - abs(candidate_row - row)
            left = (column - column_offset, candidate_row)
            if left not in occupied:
                return left
            right = (column + column_offset, candidate_row)
            if column_offset and right not in occupied:
                return right
        distance += 1


class _Control:
    def __init__(
        self,
        nodes: Nodes,
        graph_ui: GraphUIAPI,
        resolve_node_type: Callable[[str], NodeType],
        workspace_path: Path,
        open_workspace_tab: Callable[[Path], None] | None,
    ) -> None:
        self._nodes = nodes
        self._graph_ui = graph_ui
        self._resolve_node_type = resolve_node_type
        self._workspace_path = workspace_path
        self._open_workspace_tab = open_workspace_tab

    @contextmanager
    def _navigation_transaction(self) -> Iterator[None]:
        container_id = self._graph_ui.get_active_container_id()
        selected = self._graph_ui.get_selected_node()
        try:
            with self._nodes.transaction():
                yield
        except BaseException:
            # Persistent navigation rolls back with Nodes. A transient view
            # needs its navigation restored separately.
            if self._graph_ui.get_active_container_id() != container_id:
                self._graph_ui.set_active_container_id(container_id)
            if self._graph_ui.get_selected_node() != selected:
                self._graph_ui.select_node(selected)
            raise

    def enter_container(self) -> bool:
        with self._navigation_transaction():
            selected = self._existing_selection()
            if selected is None or self._nodes.get(selected, "type", "") != "container":
                return False
            self._graph_ui.set_active_container_id(str(selected))
            self._graph_ui.select_node(None)
        return True

    def leave_container(self) -> bool:
        with self._navigation_transaction():
            if not self._graph_ui.get_active_container_id():
                return False
            _, _, active_id = self._active_graph()
            if not active_id:
                self._graph_ui.set_active_container_id("")
                self._graph_ui.select_node(None)
                return True
            exited = int(active_id)
            parent_id = self._nodes.get(exited, "container_id", "")
            self._graph_ui.set_active_container_id(parent_id)
            self.select_node(exited)
        return True

    def select_node(self, node_id: int) -> bool:
        if not self.reveal_node(node_id):
            return False
        self._graph_ui.select_node(node_id)
        return True

    def reveal_node(self, node_id: int) -> bool:
        if type(node_id) is not int or not self._nodes.node_exists(node_id):
            return False
        plan = self._reveal_plan(node_id)
        if plan is None:
            return False
        self._expand_reveal_plan(plan)
        return True

    def _reveal_plan(
        self, node_id: int, *, container_id: str | None = None,
    ) -> tuple[int, ...] | None:
        nodes, edges, _ = self._active_graph(container_id)
        if node_id not in nodes:
            return None
        return calculate_reveal_plan(self._projection(nodes, edges), node_id)

    def _expand_reveal_plan(self, plan: tuple[int, ...]) -> None:
        for collapsed_node_id in plan:
            self._graph_ui.set_node_collapsed(collapsed_node_id, False)

    def get_selected_info(self) -> NodeInfo | None:
        selected = self._graph_ui.get_selected_node()
        if type(selected) is not int or selected <= 0:
            return None
        try:
            properties = _effective_properties(self._nodes.get_all(selected))
        except NodeNotFoundError:
            return None
        return NodeInfo(
            node_id=selected,
            properties={
                **properties,
                "weight": _weight(properties["weight"]),
                "h_weight": _weight(properties["h_weight"]),
            },
        )

    def get_selected_agent_input(self) -> str | None:
        selected = self._existing_selection()
        if selected is None:
            raise NodeNotFoundError("No existing node is selected")
        node_type_name = self._nodes.get_all(selected).get("type", _PROPERTY_DEFAULTS["type"])
        try:
            node_type = self._resolve_node_type(node_type_name)
            agent_input = node_type.get_agent_input(
                NodeContext(selected, self._workspace_path, self._nodes)
            )
        except Exception:
            return None
        return agent_input if isinstance(agent_input, str) else None

    def search_titles(self, query: str) -> tuple[TitleSearchResult, ...]:
        if not isinstance(query, str):
            raise ValueError("query must be a string")
        needle = query.strip().casefold()
        if not needle:
            return ()

        results: list[TitleSearchResult] = []
        for node_id in self._nodes.list_nodes():
            try:
                properties = self._nodes.get_many(
                    [node_id], ["title", "type", "status"]
                )[node_id]
            except ValueError:
                # The graph may change between listing nodes and reading an
                # assignment. A deleted node is no longer a search result.
                continue
            properties = _effective_properties(properties)
            if not properties["title"] or needle not in properties["title"].casefold():
                continue
            results.append(
                TitleSearchResult(
                    node_id=node_id,
                    title=properties["title"],
                    type=properties["type"],
                    status=properties["status"],
                )
            )
        return tuple(results)

    def select_search_result(self, node_id: int) -> bool:
        if type(node_id) is not int or node_id <= 0:
            return False
        with self._navigation_transaction():
            if not self._nodes.node_exists(node_id):
                return False
            container_id = self._nodes.get(node_id, "container_id", "")
            plan = self._reveal_plan(node_id, container_id=container_id)
            if plan is None:
                return False
            if container_id != self._graph_ui.get_active_container_id():
                self._graph_ui.set_active_container_id(container_id)
            self._expand_reveal_plan(plan)
            self._graph_ui.select_node(node_id)
        return True

    def get_active_layout(self) -> str:
        container_id = self._graph_ui.get_active_container_id()
        if container_id:
            _, container_id = self._active_members(container_id)
        return self._graph_ui.get_container_layout(container_id)

    def set_active_layout(self, layout_id: str) -> None:
        with self._nodes.transaction():
            _, _, container_id = self._active_graph()
            if layout_id == "free":
                self._initialize_free_coordinates(container_id)
            self._graph_ui.set_container_layout(container_id, layout_id)

    def move_selected_free(self, direction: Direction) -> int | None:
        if not isinstance(direction, Direction):
            raise ValueError("direction must be a Direction")
        with self._nodes.transaction():
            members, container_id = self._active_members()
            if self._graph_ui.get_container_layout(container_id) != "free":
                return None
            selected = self._graph_ui.get_selected_node()
            if type(selected) is not int or selected not in members:
                return None

            cell = _free_cell(self._nodes.get_all(selected))
            dx, dy = _DIRECTION_DELTAS[direction]
            if cell is None:
                self._set_free_coordinates(selected, str(dx), str(dy))
            elif dx:
                self._nodes.set(selected, "free_x", str(cell[0] + dx))
            else:
                self._nodes.set(selected, "free_y", str(cell[1] + dy))
            return selected

    def move(self, direction: Direction) -> int | None:
        members, container_id = self._active_members()
        if self._graph_ui.get_container_layout(container_id) == "free":
            return self._move_free_selection(members, direction)

        projection = self._projection(members, self._member_edges(members))
        selected = self._existing_selection(projection)
        if selected is None:
            if not projection.nodes:
                return None
            selected = projection.nodes[0]
            self._graph_ui.select_node(selected)
            return selected

        layout = calculate_mind_map_layout(projection.visible_forest)
        lookup = {
            Direction.LEFT: layout.left,
            Direction.RIGHT: layout.right,
            Direction.UP: layout.up,
            Direction.DOWN: layout.down,
        }
        if not isinstance(direction, Direction):
            raise ValueError("direction must be a Direction")
        target = lookup[direction](selected)
        if target is None:
            return selected
        self._graph_ui.select_node(target)
        return target

    def _move_free_selection(self, members: list[int], direction: Direction) -> int | None:
        if not isinstance(direction, Direction):
            raise ValueError("direction must be a Direction")
        properties = self._nodes.get_many(members, ["free_x", "free_y"])
        cells = {node: _free_cell(values) or (0, 0) for node, values in properties.items()}
        if not cells:
            return None

        selected = self._graph_ui.get_selected_node()
        if selected not in cells:
            first = min(cells)
            self._graph_ui.select_node(first)
            return first

        x, y = cells[selected]
        step_x, step_y = _DIRECTION_DELTAS[direction]
        id_step = step_x + step_y
        shared = min(
            (node for node, cell in cells.items() if cell == (x, y) and (node - selected) * id_step > 0),
            key=lambda node: abs(node - selected),
            default=None,
        )
        if shared is not None:
            self._graph_ui.select_node(shared)
            return shared

        best: tuple[bool, int, int] | None = None
        for node, (column, row) in cells.items():
            dx, dy = column - x, row - y
            if dx * step_x + dy * step_y <= 0:
                continue
            off_axis = dy != 0 if step_x else dx != 0
            rank = (off_axis, abs(dx) + abs(dy), node)
            if best is None or rank < best:
                best = rank
        if best is None:
            return selected
        target = best[2]
        self._graph_ui.select_node(target)
        return target

    def create_output(self) -> int | None:
        return self._create_connected_node(output=True)

    def create_input(self) -> int | None:
        return self._create_connected_node(output=False)

    def _create_connected_node(self, *, output: bool) -> int | None:
        with self._navigation_transaction():
            members, active_id = self._active_members()
            cell = None
            if self._graph_ui.get_container_layout(active_id) == "free":
                selected = self._graph_ui.get_selected_node()
                if type(selected) is not int or selected not in members:
                    return None
                cell = self._free_creation_cell(members, active_id, selected, 1 if output else -1)
            else:
                selected = self._existing_selection(self._projection(members, self._member_edges(members)))
                if selected is None:
                    return None

            new_node = self._create_node(active_id)
            if cell is not None:
                self._set_free_coordinates(new_node, str(cell[0]), str(cell[1]))
            source, target = (selected, new_node) if output else (new_node, selected)
            self._nodes.connect(source, target)
            if cell is not None:
                self._graph_ui.select_node(new_node)
            else:
                self.select_node(new_node)
        return new_node

    def _free_creation_cell(
        self, members: list[int], container_id: str, selected: int, column_offset: int,
    ) -> tuple[int, int]:
        cells = self._initialized_free_cells(members, container_id)
        x, row = cells[selected]
        column = x + column_offset
        occupied_rows = {y for x, y in cells.values() if x == column}
        return column, _nearest_free_row(row, occupied_rows.__contains__)

    def _initialized_free_cells(
        self, members: list[int], container_id: str,
    ) -> dict[int, tuple[int, int]]:
        keys = ["free_x", "free_y"]
        properties = self._nodes.get_many(members, keys)
        if any(_free_cell(values) is None for values in properties.values()):
            self._initialize_free_coordinates(container_id)
            properties = self._nodes.get_many(members, keys)
        return {
            node: (int(values["free_x"]), int(values["free_y"]))
            for node, values in properties.items()
        }

    def create_node(self) -> int:
        with self._navigation_transaction():
            _, _, active_id = self._active_graph()
            new_node = self._create_node(active_id)
            self._graph_ui.select_node(new_node)
        return new_node

    def _create_node(self, container_id: str) -> int:
        if container_id:
            return self._nodes.create_node(container_id=container_id)
        return self._nodes.create_node()

    def delete_selected(self) -> int | None:
        with self._navigation_transaction():
            members, edges, _ = self._active_graph()
            selected = self._existing_selection(self._projection(members, edges))
            if selected is None:
                return None
            is_container = self._nodes.get(selected, "type", "") == "container"
            if is_container:
                deleted = self._delete_container(selected)
            else:
                self._nodes.delete_node(selected)
                deleted = {selected}
            first_input = next(
                (
                    source for source, target in edges
                    if target == selected and source not in deleted
                ),
                None,
            )
            if first_input is not None or is_container:
                self._graph_ui.select_node(first_input)
        return selected

    def _delete_container(self, container_id: int) -> set[int]:
        properties = self._nodes.get_many(
            self._nodes.list_nodes(), ["type", "container_id"],
        )
        children: dict[str, list[int]] = defaultdict(list)
        for node_id, values in properties.items():
            children[values.get("container_id", "")].append(node_id)

        pending = [container_id]
        visited: set[int] = set()
        while pending:
            node_id = pending.pop()
            if node_id in visited:
                continue
            visited.add(node_id)
            if properties[node_id].get("type") == "container":
                pending.extend(children.get(str(node_id), ()))
            self._nodes.delete_node(node_id)
        return visited

    def connect(self, target_id: int) -> bool:
        with self._nodes.transaction():
            members, internal_edges, _ = self._active_graph()
            selected = self._existing_selection(self._projection(members, internal_edges))
            if (
                selected is None
                or type(target_id) is not int
                or target_id == selected
                or target_id not in members
            ):
                return False

            edge = (selected, target_id)
            edges = self._nodes.list_edges()
            if edge not in edges:
                order = TopologicalSorter()
                for source, target in (*edges, edge):
                    order.add(target, source)
                try:
                    order.prepare()
                except CycleError:
                    return False
            self._nodes.connect(*edge)
        return True

    def disconnect(self, other_id: int) -> bool:
        selected = self._existing_selection()
        if (
            selected is None
            or type(other_id) is not int
            or other_id == selected
            or not self._nodes.node_exists(other_id)
        ):
            return False
        self._nodes.disconnect(selected, other_id)
        self._nodes.disconnect(other_id, selected)
        return True

    def disconnect_all(self) -> int | None:
        selected = self._existing_selection()
        if selected is None:
            return None
        connected_edges = {
            (source, selected) for source in self._nodes.inputs(selected)
        }
        connected_edges.update(
            (selected, target) for target in self._nodes.outputs(selected)
        )
        for source, target in connected_edges:
            self._nodes.disconnect(source, target)
        return len(connected_edges)

    def set_node_width(self, width: int) -> bool:
        if type(width) is not int or width < 3:
            return False
        self._graph_ui.set_node_width(width)
        return True

    def _selected_column(self) -> tuple[str, str, int, int] | None:
        selected = self._graph_ui.get_selected_node()
        if selected is None:
            return None
        members, container_id = self._active_members()
        if selected not in members:
            return None
        layout_id = self._graph_ui.get_container_layout(container_id)
        if layout_id == "free":
            column, _ = _free_cell(self._nodes.get_all(selected)) or (0, 0)
            return container_id, layout_id, column, 8

        projection = self._projection(members, self._member_edges(members))
        if selected not in projection.nodes:
            return None
        layout = calculate_mind_map_layout(projection.visible_forest).layout
        column = next(
            placement.column for component in layout.components
            for placement in component.placements if placement.node_id == selected
        )
        has_indicator = any(
            node in projection.collapsed_branch_ids
            for component in layout.components if column < len(component.columns)
            for node in component.columns[column]
        )
        return container_id, layout_id, column, 6 if has_indicator else 3

    def set_selected_column_width(self, width: int | None) -> bool:
        if width is not None and (type(width) is not int or width < 3):
            return False
        with self._nodes.transaction():
            selected = self._selected_column()
            if selected is None:
                return False
            container_id, layout_id, column, _ = selected
            self._graph_ui.set_column_width(container_id, layout_id, column, width)
        return True

    def adjust_selected_column_width(self, delta: int) -> int | None:
        with self._nodes.transaction():
            selected = self._selected_column()
            if selected is None:
                return None
            container_id, layout_id, column, minimum = selected
            widths = self._graph_ui.get_column_widths(container_id, layout_id)
            current = max(minimum, widths.get(column, self._graph_ui.get_node_width()))
            width = max(minimum, current + delta)
            if width != current:
                self._graph_ui.set_column_width(container_id, layout_id, column, width)
            return width

    def set_node_height(self, height: int) -> bool:
        if type(height) is not int or height < 1:
            return False
        self._graph_ui.set_node_height(height)
        return True

    def toggle_node_ids(self) -> bool:
        show = not self._graph_ui.get_show_node_ids()
        self._graph_ui.set_show_node_ids(show)
        return show

    def toggle_selected_collapse(self) -> bool | None:
        members, edges, _ = self._active_graph()
        graph = self._projection(members, edges)
        selected = self._existing_selection(graph)
        if selected is None or not graph.forest.children[selected]:
            return None
        collapsed = selected not in graph.collapsed_node_ids
        self._graph_ui.set_node_collapsed(selected, collapsed)
        return collapsed

    def set_selected_type(self, type: str) -> bool:
        if not isinstance(type, str) or not type:
            return False
        with self._nodes.transaction():
            selected = self._existing_selection()
            if selected is None:
                return False
            if type != "container" and self._nodes.get(selected, "type", "") == "container":
                return False
            self._nodes.set(selected, "type", type)
        return True

    def set_selected_param(self, param: str) -> bool:
        if not isinstance(param, str):
            return False
        selected = self._existing_selection()
        if selected is None:
            return False
        self._nodes.set(selected, "param", param)
        return True

    def set_selected_color(self, color: str) -> bool:
        if color not in (*NODE_COLORS, ""):
            return False
        selected = self._existing_selection()
        if selected is None:
            return False
        if color:
            self._nodes.set(selected, "color", color)
        else:
            self._nodes.delete_property(selected, "color")
        return True

    def set_selected_title(self, title: str) -> bool:
        if not isinstance(title, str):
            return False
        selected = self._existing_selection()
        if selected is None:
            return False
        self._nodes.set(selected, "title", title)
        return True

    def set_selected_status(self, status: str) -> bool:
        if status not in {
            "none",
            "progress",
            "success",
            "warning",
            "failure",
        }:
            return False
        selected = self._existing_selection()
        if selected is None:
            return False
        self._nodes.set(selected, "status", status)
        return True

    def set_selected_note(self, note: str) -> bool:
        if not isinstance(note, str):
            return False
        selected = self._existing_selection()
        if selected is None:
            return False
        self._nodes.set(selected, "note", note)
        return True

    def set_selected_tags(self, tags: str) -> bool:
        if not isinstance(tags, str):
            return False
        selected = self._existing_selection()
        if selected is None:
            return False
        self._nodes.set(selected, "tags", tags)
        return True

    def set_selected_weight(self, weight: int) -> bool:
        if type(weight) is not int:
            return False
        selected = self._existing_selection()
        if selected is None:
            return False
        self._nodes.set(selected, "weight", str(weight))
        return True

    def set_selected_h_weight(self, h_weight: int) -> bool:
        if type(h_weight) is not int:
            return False
        with self._nodes.transaction():
            selected = self._existing_selection()
            if selected is None:
                return False
            if h_weight:
                self._nodes.set(selected, "h_weight", str(h_weight))
            else:
                self._nodes.delete_property(selected, "h_weight")
            self.reveal_node(selected)
        return True

    def copy_selected(self, *, include_outputs: bool = False) -> str | None:
        try:
            with self._nodes.transaction():
                selected = self._graph_ui.get_selected_node()
                if selected is None:
                    return None
                root_properties = self._nodes.get_all(selected)
                properties = {selected: root_properties}
                edges: list[tuple[int, int]] = []
                if include_outputs or root_properties.get("type") == "container":
                    node_ids = self._nodes.list_nodes()
                    membership = self._nodes.get_many(node_ids, ["type", "container_id"])
                    if include_outputs:
                        requested = self._graph_ui.get_active_container_id()
                        if requested:
                            # Resolve stale UI state without using the projection for copying.
                            _, _, requested = filter_container_graph(
                                node_ids, [], membership, requested,
                            )
                        if root_properties.get("container_id", "") != requested:
                            return None
                    included, edges = collect_fragment(
                        selected, membership, self._nodes.list_edges(),
                        include_outputs=include_outputs,
                    )
                    for node_id in included - properties.keys():
                        properties[node_id] = self._nodes.get_all(node_id)
        except NodeNotFoundError:
            return None
        return encode_fragment(selected, properties, edges)

    def paste_selected(self, clipboard_text: str) -> int | None:
        fragment = decode_fragment(clipboard_text)
        if fragment is None:
            return None

        try:
            with self._nodes.transaction():
                selected = self._graph_ui.get_selected_node()
                if selected is None:
                    return None
                members, active_id = self._active_members()
                if selected not in members:
                    return None

                placements = {}
                if self._graph_ui.get_container_layout(active_id) == "free":
                    placements = self._free_paste_cells(fragment, members, active_id, selected)

                new_ids = {
                    original_id: self._nodes.create_node()
                    for original_id in fragment.properties
                }
                for original_id, properties in fragment.properties.items():
                    node_id = new_ids[original_id]
                    parent = fragment.parents.get(original_id)
                    container_id = active_id if parent is None else str(new_ids[parent])
                    if container_id:
                        self._nodes.set(node_id, "container_id", container_id)
                    cell = placements.get(original_id)
                    for key, value in properties.items():
                        if key != "container_id" and (cell is None or key not in ("free_x", "free_y")):
                            self._nodes.set(node_id, key, value)
                    if cell is not None:
                        self._set_free_coordinates(node_id, str(cell[0]), str(cell[1]))
                for source, target in fragment.edges:
                    self._nodes.connect(new_ids[source], new_ids[target])
                new_root = new_ids[fragment.root]
                self._nodes.connect(selected, new_root)
        except NodesError:
            return None
        return new_root

    def _free_paste_cells(
        self, fragment: _Fragment, members: list[int], container_id: str, selected: int,
    ) -> dict[int, tuple[int, int]]:
        top_level = {
            node: values for node, values in fragment.properties.items() if node not in fragment.parents
        }
        if len(top_level) == 1:
            return {fragment.root: self._free_creation_cell(members, container_id, selected, 1)}

        positions = {
            node: cell for node, values in top_level.items() if (cell := _free_cell(values)) is not None
        }
        if len(positions) != len(top_level) or len(set(positions.values())) != len(top_level):
            edges = [(source, target) for source, target in fragment.edges if source in top_level and target in top_level]
            positions = _mind_map_cells(list(top_level), edges, top_level)

        existing = self._initialized_free_cells(members, container_id)
        selected_x, selected_y = existing[selected]
        root_x, root_y = positions[fragment.root]
        column_shift = selected_x + 1 - root_x
        offsets = {node: (x + column_shift, y - root_y) for node, (x, y) in positions.items()}
        occupied = set(existing.values())
        row = _nearest_free_row(selected_y, lambda row: any(
            (x, row + dy) in occupied for x, dy in offsets.values()
        ))
        return {node: (x, row + dy) for node, (x, dy) in offsets.items()}

    def execute_selected(self) -> bool:
        selected = self._existing_selection()
        if selected is None:
            return False
        node_type = self._resolve_node_type(self._nodes.get(selected, "type", "void"))
        node_type.execute(
            NodeContext(
                node_id=selected,
                workspace_path=self._workspace_path,
                nodes=self._nodes,
                open_workspace_tab=self._open_workspace_tab,
            )
        )
        return True

    def kill_selected(self) -> None:
        selected = self._graph_ui.get_selected_node()
        if selected is None:
            return
        delegate = delegated_execution_node(self._nodes, selected)
        if delegate is None:
            sessions.kill(self._workspace_path, selected)
        else:
            sessions.kill(self._workspace_path, selected, delegated_node_id=delegate)

    def _initialize_free_coordinates(self, container_id: str) -> None:
        if not isinstance(container_id, str):
            raise ValueError("container ID must be a string")
        with self._nodes.transaction():
            members, edges, effective_id = self._active_graph(container_id)
            if effective_id != container_id:
                raise ValueError(f"invalid container ID {container_id!r}")

            properties = self._nodes.get_many(
                members, ["free_x", "free_y", "weight", "h_weight"],
            )
            occupied: set[tuple[int, int]] = set()
            uninitialized: set[int] = set()
            for node_id, values in properties.items():
                cell = _free_cell(values)
                if cell is not None:
                    occupied.add(cell)
                else:
                    uninitialized.add(node_id)
            if not uninitialized:
                return

            for node_id, (preferred_x, preferred_y) in _mind_map_cells(members, edges, properties).items():
                if node_id in uninitialized:
                    cell = _nearest_unoccupied_cell(preferred_x, preferred_y, occupied)
                    column, row = cell
                    self._set_free_coordinates(node_id, str(column), str(row))
                    occupied.add(cell)

    def _set_free_coordinates(self, node_id: int, x: str, y: str) -> None:
        self._nodes.set(node_id, "free_x", x)
        self._nodes.set(node_id, "free_y", y)

    def _active_graph(self, container_id: str | None = None) -> tuple[list[int], list[tuple[int, int]], str]:
        members, effective_id = self._active_members(container_id)
        return members, self._member_edges(members), effective_id

    def _active_members(self, container_id: str | None = None) -> tuple[list[int], str]:
        nodes = self._nodes.list_nodes()
        if container_id is None:
            container_id = self._graph_ui.get_active_container_id()
        members, _, effective_id = filter_container_graph(
            nodes,
            [],
            self._nodes.get_many(nodes, ["type", "container_id"]),
            container_id,
        )
        return members, effective_id

    def _member_edges(self, members: list[int]) -> list[tuple[int, int]]:
        member_ids = set(members)
        return [
            (source, target) for source, target in self._nodes.list_edges()
            if source in member_ids and target in member_ids
        ]

    def _projection(self, nodes: list[int], edges: list[tuple[int, int]]) -> MindMapProjection:
        return calculate_mind_map_projection(
            nodes, edges, self._graph_ui.get_collapsed_node_ids(),
            self._nodes.get_many(nodes, ["weight", "h_weight"]),
        )

    def _existing_selection(
        self,
        projection: MindMapProjection | None = None,
    ) -> int | None:
        selected = self._graph_ui.get_selected_node()
        if selected is None:
            return None
        if projection is None:
            members, edges, _ = self._active_graph()
            projection = self._projection(members, edges)
        if selected not in projection.nodes:
            return None
        return selected


def open_control(
    nodes: Nodes,
    graph_ui: GraphUIAPI,
    resolve_node_type: Callable[[str], NodeType],
    *,
    workspace_path: Path,
    open_workspace_tab: Callable[[Path], None] | None = None,
) -> ControlAPI:
    return _Control(nodes, graph_ui, resolve_node_type, workspace_path, open_workspace_tab)
