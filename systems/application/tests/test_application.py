"""Integration coverage for the composed Textual workspace."""

import asyncio
from contextlib import closing

import pytest
from textual.widgets import Input, Static

from systems.application.app import SloonApp
from systems.graph_ui import open_graph_ui
from systems.nodes import Nodes
from systems.storage import Storage
from systems.visualization import GraphViewport
from systems.visualization.impl import visualization


@pytest.mark.parametrize("layout", ["mind-map", "free"])
def test_sidebar_and_terminal_resize_reuse_graph_snapshot(tmp_path, monkeypatch, layout):
    workspace = tmp_path / "layout.sloon"
    with closing(Storage.initialize(workspace)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        first = nodes.create_node(type="container", title="Group", free_x="0", free_y="0")
        second = nodes.create_node(title="Second", container_id=str(first), free_x="2", free_y="1")
        third = nodes.create_node(title="Third", container_id=str(first), free_x="3", free_y="1")
        nodes.connect(second, third)
        graph_ui.set_active_container_id(str(first))
        graph_ui.set_container_layout(str(first), layout)
        graph_ui.select_node(third)

        app = SloonApp(nodes, graph_ui, workspace, connection)

        def unexpected(*_args, **_kwargs):
            pytest.fail("A viewport resize or an idle tick recalculated the graph")

        monkeypatch.setattr(visualization, "_read_dependency_state", unexpected)
        monkeypatch.setattr(visualization, "_calculate_layout", unexpected)
        monkeypatch.setattr(visualization, "_route_free_edges", unexpected)
        changes = connection.total_changes

        async def exercise():
            async with app.run_test(size=(100, 30)) as pilot:
                viewport = app.query_one(GraphViewport)
                sidebar = app.query_one("#control-sidebar")
                assert not sidebar.display
                assert (viewport.size.width, viewport.size.height) == (100, 30)
                await pilot.press("tab")
                assert sidebar.display
                assert viewport.size.width + sidebar.size.width == 100
                assert viewport.size.width < 100
                details = app.query_one("#selected-node-info", Static).content.plain
                assert f"SELECTED NODE  #{third}" in details
                assert "─" * (sidebar.size.width - 2) in details
                await pilot.resize_terminal(72, 22)
                assert viewport.size.width + sidebar.size.width == 72
                assert viewport.size.height == 22
                await pilot.press("tab")
                assert not sidebar.display
                assert (viewport.size.width, viewport.size.height) == (72, 22)
                await pilot.pause(0.2)
                assert app.screen.focused is None

        asyncio.run(exercise())
        assert connection.total_changes == changes
        assert graph_ui.get_active_container_id() == str(first)
        assert graph_ui.get_selected_node() == third


def test_hidden_sidebar_operations_and_editing_refresh_without_polling(tmp_path, monkeypatch):
    workspace = tmp_path / "editing.sloon"
    with closing(Storage.initialize(workspace)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        graph_ui.set_node_width(18)
        first = nodes.create_node(title="First")
        second = nodes.create_node(title="Second")
        nodes.connect(first, second)
        graph_ui.select_node(first)
        app = SloonApp(nodes, graph_ui, workspace, connection)
        monkeypatch.setattr(app, "set_interval", lambda *_args, **_kwargs: None)

        async def exercise():
            async with app.run_test() as pilot:
                sidebar = app.query_one("#control-sidebar")
                input_field = app.query_one(Input)
                canvas = app.query_one(visualization._GraphCanvas)

                await pilot.press("space")
                assert "Second" not in canvas.render().plain
                await pilot.press("space", "l")
                assert graph_ui.get_selected_node() == second
                assert canvas._snapshot.selected_node == second

                await pilot.press("t", "space", "x", "tab")
                assert input_field.has_focus
                assert input_field.value == "Second x"
                assert not sidebar.display
                await pilot.press("enter")
                assert nodes.get(second, "title") == "Second x"
                assert "Second x" in canvas.render().plain
                assert app.screen.focused is None

                await pilot.press("colon", *"layout", "space", *"free", "enter", "right")
                assert graph_ui.get_container_layout("") == "free"
                assert nodes.get(second, "free_x") == "2"
                assert canvas._snapshot.forest is None

                await pilot.press("slash", *"first")
                assert app.query_one("#search-results-scroll").display
                assert "First" in app.query_one("#search-results", Static).content.plain
                await pilot.press("enter", "o")
                created = graph_ui.get_selected_node()
                assert created in nodes.list_nodes()
                assert created in nodes.outputs(first)
                assert canvas._snapshot.selected_node == created
                await pilot.press("colon", "d", "enter")
                assert created not in nodes.list_nodes()
                assert created not in canvas._snapshot.raw_nodes
                assert not sidebar.display

        asyncio.run(exercise())


def test_external_changes_refresh_graph_sidebar_and_active_search(tmp_path):
    workspace = tmp_path / "external.sloon"
    with closing(Storage.initialize(workspace)) as storage, closing(Storage.open(workspace)) as other:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        graph_ui.set_node_width(18)
        first = nodes.create_node(title="First")
        graph_ui.select_node(first)
        other_nodes = Nodes(other.connection())
        other_ui = open_graph_ui(other.connection())
        app = SloonApp(nodes, graph_ui, workspace, connection)

        async def exercise():
            async with app.run_test() as pilot:
                canvas = app.query_one(visualization._GraphCanvas)
                await pilot.press("tab")
                second = other_nodes.create_node(title="External")
                other_nodes.connect(first, second)
                other_ui.select_node(second)
                await pilot.pause(0.3)
                assert "External" in canvas.render().plain
                assert canvas._snapshot.selected_node == second
                details = app.query_one("#selected-node-info", Static)
                assert f"SELECTED NODE  #{second}" in details.content.plain

                await pilot.press("tab", "slash", *"external")
                assert not app.query_one("#control-sidebar").display
                third = other_nodes.create_node(title="External extra")
                await pilot.pause(0.3)
                assert "2 matches" in app.query_one("#search-results", Static).content.plain
                assert third in canvas._snapshot.raw_nodes

        asyncio.run(exercise())
