"""Real workspace tests for the Visualization startup and polling boundaries."""

import asyncio
from contextlib import closing
import sqlite3

import pytest
from rich.cells import cell_len
from rich.style import Style
from textual.containers import ScrollableContainer
from textual.geometry import Region

from systems.control import Direction, open_control
from systems.free_layout.edge_routing import EdgeRoute
from systems.geometry import Rect
from systems.graph_ui import open_graph_ui
from systems.node_types import resolve_node_type
from systems.nodes import Nodes
from systems.visualization import app as visualization_app
from systems.visualization.impl import visualization as visualization_impl
from systems.visualization.impl.visualization import _GraphCanvas, _VisualizationApp


def open_database(path):
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@pytest.fixture
def start_viewer(monkeypatch, tmp_path):
    viewers = []
    monkeypatch.setattr(_VisualizationApp, "run", lambda app: viewers.append(app))

    def start(nodes, graph_ui):
        visualization_app.main(nodes, graph_ui, tmp_path)
        return viewers.pop()

    return start


def test_weight_changes_recalculate_vertical_placement_and_root(start_viewer, tmp_path):
    with closing(open_database(tmp_path / "weights.db")) as connection:
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        root = nodes.create_node(title="Root")
        upper = nodes.create_node(title="Upper", weight="1")
        middle = nodes.create_node(title="Middle")
        lower = nodes.create_node(title="Lower", weight="-1")
        for child in (upper, middle, lower):
            nodes.connect(root, child)
        edges = nodes.list_edges()
        app = start_viewer(nodes, graph_ui)

        async def exercise():
            async with app.run_test() as pilot:
                canvas = app.query_one(_GraphCanvas)
                before = canvas.render().plain
                assert before.index("Upper") < before.index("Middle") < before.index("Lower")
                nodes.set(middle, "weight", "2")
                await pilot.pause(0.25)
                after = canvas.render().plain
                assert after.index("Middle") < after.index("Upper") < after.index("Lower")
                assert after.splitlines()[1].startswith("│Root")

                nodes.set(middle, "h_weight", "2")
                await pilot.pause(0.25)
                assert canvas.render().plain.splitlines()[1].startswith("│Middle")

        asyncio.run(exercise())
        assert nodes.list_edges() == edges
        assert graph_ui.get_selected_node() is None


def test_cross_container_search_result_is_revealed_and_scrolled_into_view(start_viewer, tmp_path):
    with closing(open_database(tmp_path / "reveal.db")) as connection:
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        graph_ui.set_show_node_ids(False)
        container = nodes.create_node(type="container", title="Steps")
        chain = [
            nodes.create_node(title=f"Step {index}", container_id=str(container))
            for index in range(10)
        ]
        for source, target in zip(chain, chain[1:]):
            nodes.connect(source, target)
        graph_ui.set_node_collapsed(chain[0], True)
        graph_ui.set_node_collapsed(chain[4], True)
        graph_ui.select_node(container)
        app = start_viewer(nodes, graph_ui)
        control = open_control(nodes, graph_ui, resolve_node_type, workspace_path=tmp_path)

        async def exercise():
            async with app.run_test(size=(40, 10)) as pilot:
                canvas = app.query_one(_GraphCanvas)
                viewport = app.query_one("#graph-viewport", ScrollableContainer)
                assert "Step 9" not in canvas.render().plain
                assert control.select_search_result(chain[-1])
                await pilot.pause(0.25)

                rows = canvas.render().plain.splitlines()
                assert all(f"Step {index}" in rows[1] for index in range(10))
                last_x = rows[1].index("Step 9") - 1
                selected_region = Region(last_x, 0, graph_ui.get_node_width(), 3)
                visible_region = viewport.scrollable_content_region.at_offset(viewport.scroll_offset)
                assert viewport.scroll_x > 0
                assert selected_region in visible_region

        asyncio.run(exercise())
        assert graph_ui.get_selected_node() == chain[-1]
        assert graph_ui.get_collapsed_node_ids() == set()


def test_builtin_titles_and_copy_borders_render_with_real_nodes(start_viewer, tmp_path):
    with closing(open_database(tmp_path / "presentations.db")) as connection:
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        blank = nodes.create_node()
        titled = nodes.create_node(type="void", title="Visible")
        nodes.create_node(type="copy", title="Broken")
        nodes.create_node(type="copy", param=str(titled))
        app = start_viewer(nodes, graph_ui)

        async def exercise():
            async with app.run_test():
                rows = app.query_one(_GraphCanvas).render().plain.splitlines()
                assert rows[1] == "│          │"
                assert rows[3].strip() == str(blank)
                assert "│Visible   │" in rows
                assert "╎Broken    ╎" in rows
                assert "╎Visible   ╎" in rows

        asyncio.run(exercise())
        assert nodes.get_all(blank) == {}


def test_external_node_renders_its_own_title_and_updates_tilde_border(start_viewer, tmp_path):
    with closing(open_database(tmp_path / "external.db")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        ui.set_show_node_ids(False)
        container = nodes.create_node(type="container")
        external = nodes.create_node(
            type="external_node", param="relay", title="Ignored", color="green",
            status="success", container_id=str(container),
        )
        candidate = nodes.create_node(tags="Relay", title="Other title")
        nodes.connect(candidate, container)
        nodes.connect(external, external)  # Even an omitted endpoint uses its tilde border.
        ui.set_active_container_id(str(container))
        app = start_viewer(nodes, ui)
        before = nodes.get_all(external)

        async def exercise():
            async with app.run_test() as pilot:
                canvas = app.query_one(_GraphCanvas)

                def check_border(*, error):
                    rendered = canvas.render()
                    assert rendered.plain.splitlines() == ["┌~~~~~~~~~~┐", "│tag:relay │", "└~~~~~~~~~~┘"]
                    for offset in (*range(12), 13, 24, *range(26, 38)):
                        style = rendered.get_style_at_offset(app.console, offset)
                        expected_color = "#FF0000" if error else "#6BCB97"
                        assert style.color == Style(color=expected_color).color
                        assert bool(style.bold) is error

                check_border(error=True)
                nodes.set(candidate, "tags", "relay")
                await pilot.pause(0.25)
                check_border(error=False)

                nodes.disconnect(candidate, container)
                await pilot.pause(0.25)
                check_border(error=True)

        asyncio.run(exercise())
        assert nodes.get_all(external) == before


def test_compact_geometry_renders_adjacent_borders_and_edges(start_viewer, tmp_path):
    with closing(open_database(tmp_path / "compact.db")) as connection:
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        graph_ui.set_node_width(8)
        graph_ui.set_show_node_ids(False)
        root = nodes.create_node()
        upper = nodes.create_node(title="Upper")
        lower = nodes.create_node(title="Lower")
        nodes.connect(root, upper)
        nodes.connect(root, lower)
        app = start_viewer(nodes, graph_ui)

        async def exercise():
            async with app.run_test():
                rows = app.query_one(_GraphCanvas).render().plain.splitlines()
                upper_y, upper_row = next((y, row) for y, row in enumerate(rows) if "Upper" in row)
                lower_y, lower_row = next((y, row) for y, row in enumerate(rows) if "Lower" in row)
                upper_x = upper_row.index("Upper") - 1
                lower_x = lower_row.index("Lower") - 1
                assert upper_x == lower_x
                assert lower_y == upper_y + 3
                assert rows[upper_y + 1][upper_x:upper_x + 8] == "└──────┘"
                assert rows[lower_y - 1][lower_x:lower_x + 8] == "■──────┐"
                assert any("▶" in row for row in rows)

        asyncio.run(exercise())


def test_startup_and_polling_display_the_active_container(start_viewer, tmp_path):
    path = tmp_path / "containers.db"
    with closing(open_database(path)) as connection, closing(open_database(path)) as control_connection:
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        container = nodes.create_node(type="container", title="Outer")
        nested = nodes.create_node(type="container", title="Inner", container_id=str(container))
        member = nodes.create_node(title="Member", container_id=str(container))
        root = nodes.create_node(title="Root")
        nodes.connect(member, root)
        graph_ui.set_node_collapsed(member, True)
        graph_ui.set_active_container_id(str(container))
        app = start_viewer(nodes, graph_ui)
        control_ui = open_graph_ui(control_connection)
        control = open_control(
            Nodes(control_connection), control_ui, resolve_node_type, workspace_path=tmp_path,
        )

        async def exercise():
            async with app.run_test() as pilot:
                canvas = app.query_one(_GraphCanvas)
                contents = canvas.render().plain
                assert "Inner" in contents and "Member" in contents
                assert "Outer" not in contents and "Root" not in contents
                assert "+" not in contents and "▶" not in contents
                assert control.select_node(nested)
                assert control.enter_container()
                await pilot.pause(0.25)
                assert not canvas.render().plain.strip()

                assert control.leave_container()
                await pilot.pause(0.25)
                contents = canvas.render().plain
                assert "Inner" in contents and "Member" in contents
                assert graph_ui.get_selected_node() == nested

                assert control.leave_container()
                await pilot.pause(0.25)
                contents = canvas.render().plain
                assert "Outer" in contents and "Root" in contents
                assert "Inner" not in contents and "Member" not in contents
                assert graph_ui.get_selected_node() == container

        asyncio.run(exercise())


def test_free_startup_scopes_members_and_preserves_sparse_grid_and_rendering(
    start_viewer, tmp_path, monkeypatch,
):
    with closing(open_database(tmp_path / "free.db")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        outside = nodes.create_node(title="Outside", free_x="-4", free_y="-3")
        outer = nodes.create_node(type="container")
        parent = nodes.create_node(
            container_id=str(outer), type="container", title="Parent", free_x=" -4 ", free_y="-3",
        )
        child = nodes.create_node(
            container_id=str(outer), type="copy", title="Child", color="green", free_x="-1", free_y="-1",
        )
        collision = nodes.create_node(container_id=str(outer), title="Collision", free_x="-04", free_y="-3")
        missing = nodes.create_node(container_id=str(outer), title="Missing", free_y="-5")
        nodes.create_node(container_id=str(outer), title="Invalid", free_x="1.5", free_y="-6")
        nodes.create_node(container_id=str(parent), title="Nested", free_x="0", free_y="0")
        nodes.connect(parent, child)
        nodes.connect(parent, outside)
        nodes.connect(parent, missing)
        nodes.connect(collision, child)
        ui.set_active_container_id(str(outer))
        ui.set_container_layout(str(outer), "free")
        ui.set_node_collapsed(parent, True)
        ui.select_node(child)
        ui.set_node_width(14)
        ui.set_node_height(2)
        properties = nodes.get_many(nodes.list_nodes(), ["free_x", "free_y"])

        def unexpected(*args):
            raise AssertionError("free mode should not read collapse state or call projection")

        monkeypatch.setattr(ui, "get_collapsed_node_ids", unexpected)
        monkeypatch.setattr(visualization_impl, "calculate_mind_map_projection", unexpected)
        app = start_viewer(nodes, ui)

        async def exercise():
            async with app.run_test(size=(70, 25)):
                canvas = app.query_one(_GraphCanvas)
                snapshot = canvas._snapshot
                assert snapshot.nodes == (parent, child, missing)
                assert snapshot.edges == ((parent, child), (parent, missing))
                assert [route.connection for route in snapshot.free_routes] == [(parent, child), (parent, missing)]
                assert not snapshot.indicator_nodes and not snapshot.omitted_node_ids
                assert snapshot.selected_node == child
                assert snapshot.rectangles[parent] == Rect(0, 0, 14, 3)
                assert snapshot.rectangles[child] == Rect(54, 6, 14, 3)
                assert snapshot.rectangles[missing] == Rect(72, 9, 14, 3)
                rendered = canvas.render()
                lines = rendered.plain.splitlines()
                child_x, child_y = 54 - snapshot.canvas.x, 6 - snapshot.canvas.y
                assert "▣ Parent" in lines[-snapshot.canvas.y]
                assert lines[child_y][child_x:child_x + 8] == " ≡ Child"
                assert all(set(line) <= set(" │─╭╮╰╯▶◀▲▼") for line in lines[child_y - 3:child_y])
                child_title = sum(len(line) + 1 for line in lines[:child_y]) + child_x + 3
                assert Style.parse("#FFFFFF on #34624D bold") in [
                    span.style for span in rendered.spans if span.start <= child_title < span.end
                ]

        asyncio.run(exercise())
        assert nodes.get_many(nodes.list_nodes(), ["free_x", "free_y"]) == properties


def test_polling_switches_layout_and_restores_mind_map_rendering(start_viewer, tmp_path):
    with closing(open_database(tmp_path / "layout-switch.db")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        root = nodes.create_node(title="Root", free_x="0", free_y="0")
        child = nodes.create_node(title="Child", free_x="2", free_y="1")
        hidden = nodes.create_node(title="Hidden", free_x="1", free_y="2")
        nodes.connect(root, child)
        nodes.connect(child, hidden)
        nodes.connect(hidden, root)
        ui.set_node_width(16)
        ui.set_node_collapsed(child, True)
        app = start_viewer(nodes, ui)

        async def exercise():
            async with app.run_test(size=(70, 25)) as pilot:
                canvas = app.query_one(_GraphCanvas)
                before = canvas.render().plain
                assert "▶" in before and "Hidden" not in before
                assert canvas._snapshot.omitted_node_ids

                ui.set_container_layout("", "free")
                await pilot.pause(0.25)
                free = canvas.render().plain
                assert "Hidden" in free
                assert len(canvas._snapshot.free_routes) == 3
                assert any(arrow in free for arrow in "◀▶▲▼")
                assert not canvas._snapshot.omitted_node_ids

                ui.set_container_layout("", "mind-map")
                await pilot.pause(0.25)
                assert canvas.render().plain == before

        asyncio.run(exercise())
        assert ui.get_collapsed_node_ids() == {child}


def test_compact_status_and_error_are_independent_with_aligned_multiline_titles(start_viewer):
    with closing(open_database(":memory:")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        ui.set_container_layout("", "free")
        ui.set_node_width(20)
        ui.set_node_height(2)
        invalid = nodes.create_node(
            type="external_node", param="missing", status="success", free_x="0", free_y="0",
        )
        nodes.create_node(type="text", title="界👩‍💻abcdefgh next", free_x="0", free_y="1")
        ui.select_node(invalid)
        app = start_viewer(nodes, ui)

        async def exercise():
            async with app.run_test() as pilot:
                canvas = app.query_one(_GraphCanvas)
                text = canvas.render()
                rows = text.plain.splitlines()
                assert rows[1][2:22] == " ↗ tag:missing ×✓   "
                for column, foreground, background in ((17, "#FFFFFF", "#AB253C"), (18, "#4ADE80", "#3A506D")):
                    offset = len(rows[0]) + 1 + column
                    assert any(
                        span.start <= offset < span.end
                        and span.style.color == Style(color=foreground).color
                        and span.style.bgcolor == Style(bgcolor=background).bgcolor
                        for span in text.spans
                    )
                assert rows[3][2:22] == f"{invalid:>20}"
                assert rows[4].startswith("   ¶ 界👩‍💻abcdefgh")
                assert rows[5].startswith("     next")
                assert {cell_len(row) for row in rows} == {24}
                cropped = canvas.render_lines(Region(5, 4, 12, 2))
                assert cropped[0].text == "界👩‍💻abcdefgh"
                assert cropped[1].text == "next        "

                ui.set_show_node_ids(False)
                await pilot.pause(0.25)
                rows = canvas.render().plain.splitlines()
                assert rows[3] == rows[6] == " " * 24
                assert str(invalid) not in rows[3]

        asyncio.run(exercise())


def test_polling_updates_overlaps_and_scrolls_to_a_moved_free_node(start_viewer, tmp_path, monkeypatch):
    path = tmp_path / "free-movement.db"
    with closing(open_database(path)) as connection, closing(open_database(path)) as writer:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        selected = nodes.create_node(title="Selected", free_x="0", free_y="0")
        neighbor = nodes.create_node(title="Neighbor", free_x="1", free_y="0")
        nodes.connect(selected, neighbor)
        ui.select_node(selected)
        ui.set_container_layout("", "free")
        ui.set_node_width(16)
        calls = []
        route_edges = visualization_impl.route_edges

        def record_routes(bounds, edges):
            calls.append((bounds, edges))
            return route_edges(bounds, edges)

        monkeypatch.setattr(visualization_impl, "route_edges", record_routes)
        app = start_viewer(nodes, ui)
        writer_nodes = Nodes(writer)
        control = open_control(writer_nodes, open_graph_ui(writer), resolve_node_type, workspace_path=tmp_path)

        async def exercise():
            async with app.run_test(size=(34, 11)) as pilot:
                canvas = app.query_one(_GraphCanvas)
                viewport = app.query_one("#graph-viewport", ScrollableContainer)
                assert "▶" in canvas.render().plain
                assert len(calls) == 1
                await pilot.pause(0.25)
                ui.select_node(neighbor)
                await pilot.pause(0.25)
                assert canvas._snapshot.selected_node == neighbor
                assert len(calls) == 1
                ui.select_node(selected)

                assert control.move_selected_free(Direction.RIGHT) == selected
                await pilot.pause(0.25)
                assert canvas._snapshot.nodes == (selected,)
                assert canvas._snapshot.collision_nodes == {selected}
                assert canvas._snapshot.free_routes == ()
                assert nodes.get(selected, "free_x") == nodes.get(neighbor, "free_x") == "1"
                assert len(calls) == 1

                with writer_nodes.transaction():
                    writer_nodes.set(selected, "free_x", "2000")
                    writer_nodes.set(selected, "free_y", "1500")
                await pilot.pause(0.25)
                rect = canvas._snapshot.rectangles[selected]
                assert (rect.x, rect.y) == (39_980, 3_000)
                assert not canvas._snapshot.collision_nodes
                assert len(calls) == 2
                bounds = canvas._snapshot.canvas
                selected_region = Region(rect.x - bounds.x, rect.y - bounds.y, rect.width, rect.height)
                visible_region = viewport.scrollable_content_region.at_offset(viewport.scroll_offset)
                assert selected_region in visible_region
                assert any("Selected" in strip.text for strip in canvas.render_lines(selected_region))

                ui.set_node_height(2)
                await pilot.pause(0.25)
                assert canvas._snapshot.rectangles[selected].height == 3
                assert len(calls) == 3
                nodes.connect(neighbor, selected)
                await pilot.pause(0.25)
                assert canvas._snapshot.edges == ((selected, neighbor), (neighbor, selected))
                assert len(calls) == 4
                ui.set_show_node_ids(False)
                await pilot.pause(0.25)
                assert not canvas._snapshot.show_node_ids
                assert len(calls) == 4

        asyncio.run(exercise())
        assert ui.get_selected_node() == selected


def test_free_collision_uses_selected_representative_color_and_connections(start_viewer, tmp_path):
    with closing(open_database(":memory:")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        ui.set_container_layout("", "free")
        ui.set_node_width(16)
        first = nodes.create_node(title="First", color="green", free_x="0", free_y="0")
        second = nodes.create_node(title="Second", color="blue", free_x="0", free_y="0")
        left = nodes.create_node(free_x="-2", free_y="0")
        right = nodes.create_node(free_x="2", free_y="0")
        nodes.connect(first, right)
        nodes.connect(second, left)
        nodes.connect(first, second)
        control = open_control(nodes, ui, resolve_node_type, workspace_path=tmp_path)
        app = start_viewer(nodes, ui)

        def title_style(canvas, node):
            state = canvas._snapshot
            rect = state.rectangles[node]
            x, y = rect.x - state.canvas.x + 3, rect.y - state.canvas.y
            offset = y * (state.canvas.width + 1) + x
            return next(span.style for span in canvas.render().spans if span.start <= offset < span.end)

        async def exercise():
            async with app.run_test(size=(110, 12)) as pilot:
                canvas = app.query_one(_GraphCanvas)
                assert canvas._snapshot.nodes == (first, left, right)
                assert len(canvas._snapshot.logical_layout.placements) == 4
                assert canvas._snapshot.edges == ((first, right),)
                assert [route.connection for route in canvas._snapshot.free_routes] == [(first, right)]
                assert "First" in canvas.render().plain and "Second" not in canvas.render().plain
                assert title_style(canvas, first) == Style(color="#000000", bgcolor="#FF0000", bold=False)

                ui.select_node(first)
                assert control.move(Direction.RIGHT) == second
                await pilot.pause(0.25)
                assert canvas._snapshot.nodes == (second, left, right)
                assert canvas._snapshot.selected_node == second
                assert canvas._snapshot.edges == ((second, left),)
                assert [route.connection for route in canvas._snapshot.free_routes] == [(second, left)]
                assert "Second" in canvas.render().plain and "First" not in canvas.render().plain
                assert title_style(canvas, second) == Style(
                    color="#000000", bgcolor="#FF0000", bold=True, underline=True,
                )

                assert control.move_selected_free(Direction.RIGHT) == second
                await pilot.pause(0.25)
                assert canvas._snapshot.nodes == (first, second, left, right)
                assert canvas._snapshot.selected_node == second
                assert not canvas._snapshot.collision_nodes
                assert {route.connection for route in canvas._snapshot.free_routes} == {
                    (first, second), (first, right), (second, left),
                }
                assert title_style(canvas, first).bgcolor == Style(bgcolor="#214235").bgcolor
                assert title_style(canvas, second).bgcolor == Style(bgcolor="#3D5D87").bgcolor

        asyncio.run(exercise())


def test_free_fallback_members_share_the_origin_without_writes_until_moved(start_viewer, tmp_path):
    with closing(open_database(":memory:")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        ui.set_container_layout("", "free")
        ui.set_node_width(16)
        explicit = nodes.create_node(title="Explicit", free_x="0", free_y="0")
        missing = nodes.create_node(title="Missing", free_y="31")
        invalid = nodes.create_node(title="Invalid", free_x="-19", free_y="wrong")
        other = nodes.create_node(title="Other", free_x="2", free_y="0")
        nodes.connect(invalid, other)
        control = open_control(nodes, ui, resolve_node_type, workspace_path=tmp_path)
        assert control.select_node(explicit)
        before = nodes.get_many(nodes.list_nodes(), ["free_x", "free_y"])
        app = start_viewer(nodes, ui)

        async def exercise():
            async with app.run_test() as pilot:
                canvas = app.query_one(_GraphCanvas)
                assert canvas._snapshot.nodes == (explicit, other)
                assert canvas._snapshot.collision_nodes == {explicit}
                assert [
                    (node.node_id, node.x, node.y) for node in canvas._snapshot.free_coordinates
                ] == [(explicit, 0, 0), (missing, 0, 0), (invalid, 0, 0), (other, 2, 0)]

                assert control.move(Direction.RIGHT) == missing
                await pilot.pause(0.25)
                assert canvas._snapshot.selected_node == missing
                assert "Missing" in canvas.render().plain
                assert canvas._snapshot.collision_nodes == {missing}

                assert control.move(Direction.RIGHT) == invalid
                await pilot.pause(0.25)
                assert canvas._snapshot.selected_node == invalid
                assert canvas._snapshot.collision_nodes == {invalid}
                assert [route.connection for route in canvas._snapshot.free_routes] == [(invalid, other)]
                assert nodes.get_many(nodes.list_nodes(), ["free_x", "free_y"]) == before

                assert control.move_selected_free(Direction.DOWN) == invalid
                await pilot.pause(0.25)
                assert canvas._snapshot.nodes == (explicit, invalid, other)
                assert canvas._snapshot.collision_nodes == {explicit}
                assert nodes.get_many(nodes.list_nodes(), ["free_x", "free_y"]) == {
                    **before, invalid: {"free_x": "0", "free_y": "1"},
                }

        asyncio.run(exercise())


def test_free_routes_render_horizontal_and_vertical_connections_in_both_directions(start_viewer):
    with closing(open_database(":memory:")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        ui.set_container_layout("", "free")
        ui.set_node_width(14)
        ui.set_show_node_ids(False)
        root = nodes.create_node(title="Root", free_x="0", free_y="0")
        right = nodes.create_node(title="Right", free_x="1", free_y="0")
        below = nodes.create_node(title="Below", free_x="0", free_y="3")
        for source, target in ((root, right), (right, root), (root, below), (below, root)):
            nodes.connect(source, target)
        app = start_viewer(nodes, ui)

        async def exercise():
            async with app.run_test():
                canvas = app.query_one(_GraphCanvas)
                lines = canvas.render().plain.splitlines()
                assert {route.connection: route.points for route in canvas._snapshot.free_routes} == {
                    (root, right): ((13, 0), (18, 0)),
                    (right, root): ((18, 0), (13, 0)),
                    (root, below): ((6, 0), (6, 6)),
                    (below, root): ((6, 6), (6, 0)),
                }
                assert lines[1][16:20] == "◀──▶"
                assert [line[8] for line in lines[2:7]] == ["▲", "│", "│", "│", "▼"]
                assert "Root" in lines[1] and "Right" in lines[1] and "Below" in lines[7]
                assert canvas._snapshot.canvas == Region(-2, -1, 36, 10)

        asyncio.run(exercise())


def test_free_routes_draw_crossings_and_junctions(start_viewer):
    with closing(open_database(":memory:")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        ui.set_container_layout("", "free")
        ui.set_node_width(8)
        ui.set_show_node_ids(False)
        left = nodes.create_node(free_x="0", free_y="2")
        right = nodes.create_node(free_x="4", free_y="2")
        above = nodes.create_node(free_x="2", free_y="0")
        below = nodes.create_node(free_x="2", free_y="4")
        branch = nodes.create_node(free_x="3", free_y="0")
        nodes.connect(left, right)
        nodes.connect(above, below)
        nodes.connect(left, branch)
        app = start_viewer(nodes, ui)

        async def exercise():
            async with app.run_test():
                canvas = app.query_one(_GraphCanvas)
                lines = canvas.render().plain.splitlines()
                assert lines[5][29] == "┼"
                assert lines[5][36] == "┴"
                assert lines[5][49] == "▶"
                assert lines[8][29] == "▼"

        asyncio.run(exercise())


def test_free_routes_detour_around_obstacles_and_extend_canvas(start_viewer):
    with closing(open_database(":memory:")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        ui.set_container_layout("", "free")
        ui.set_node_width(14)
        ui.set_show_node_ids(False)
        left = nodes.create_node(title="Left", free_x="0", free_y="0")
        obstacle = nodes.create_node(title="Block", free_x="1", free_y="0")
        right = nodes.create_node(title="Right", free_x="2", free_y="0")
        nodes.connect(left, right)
        app = start_viewer(nodes, ui)

        async def exercise():
            async with app.run_test():
                canvas = app.query_one(_GraphCanvas)
                snapshot = canvas._snapshot
                assert snapshot.rectangles[obstacle] == Rect(18, 0, 14, 2)
                assert snapshot.canvas == Region(-2, -2, 54, 5)
                lines = canvas.render().plain.splitlines()
                assert "╭" in lines[1] and "╮" in lines[1]
                assert lines[2][37] == "▶"
                assert lines[1][20:34] == "─" * 14
                assert lines[2][20:34] == " · Block      "
                assert lines[3][20:34] == " " * 14
                assert canvas.render_lines(Region(20, 1, 14, 2))[0].text == "─" * 14

        asyncio.run(exercise())


def test_free_routes_use_the_separator_for_adjacent_bodies_and_skip_unroutable_edges(start_viewer, monkeypatch):
    with closing(open_database(":memory:")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        ui.set_container_layout("", "free")
        ui.set_node_width(14)
        above = nodes.create_node(title="Above", free_x="0", free_y="0")
        below = nodes.create_node(title="Below", free_x="0", free_y="1")
        right = nodes.create_node(title="Right", free_x="1", free_y="0")
        nodes.connect(above, below)
        nodes.connect(below, above)
        nodes.connect(above, right)
        route_edges = visualization_impl.route_edges

        def inject_unroutable(bounds, edges):
            return tuple(
                EdgeRoute(route.connection, None) if route.connection == (above, right) else route
                for route in route_edges(bounds, edges)
            )

        monkeypatch.setattr(visualization_impl, "route_edges", inject_unroutable)
        app = start_viewer(nodes, ui)

        async def exercise():
            async with app.run_test():
                canvas = app.query_one(_GraphCanvas)
                snapshot = canvas._snapshot
                assert snapshot.rectangles[above] == Rect(0, 0, 14, 2)
                assert snapshot.rectangles[below] == Rect(0, 2, 14, 2)
                assert snapshot.canvas == Region(-2, -1, 36, 6)
                assert [route.connection for route in snapshot.free_routes] == [(above, below), (below, above)]
                lines = canvas.render().plain.splitlines()
                assert lines[2][8] == "↕"
                assert lines[2][15] == str(above)
                assert "Above" in lines[1] and "Below" in lines[3] and "Right" in lines[1]
                assert all(line[16:20] == "    " for line in lines)

        asyncio.run(exercise())


def test_polling_recomputes_omission_marks_without_changing_stored_graph(start_viewer, tmp_path):
    with closing(open_database(tmp_path / "omissions.db")) as connection:
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        ui.set_show_node_ids(False)
        root, child, leaf = [nodes.create_node() for _ in range(3)]
        for edge in ((root, child), (child, leaf), (root, leaf)):
            nodes.connect(*edge)
        stored_edges = nodes.list_edges()
        app = start_viewer(nodes, ui)

        async def exercise():
            async with app.run_test() as pilot:
                canvas = app.query_one(_GraphCanvas)
                assert canvas.render().plain.count("oooooooooooo") == 4
                assert nodes.list_edges() == stored_edges

                nodes.disconnect(root, leaf)
                await pilot.pause(0.25)
                assert "oooooooooooo" not in canvas.render().plain
                assert canvas.render().plain.count("▶") == 2

        asyncio.run(exercise())
        assert nodes.list_edges() == [(root, child), (child, leaf)]
        assert nodes.get_many([root, child, leaf], ["weight", "color"]) == {
            root: {}, child: {}, leaf: {},
        }
        assert [nodes.get_all(node) for node in (root, child, leaf)] == [{}, {}, {}]
