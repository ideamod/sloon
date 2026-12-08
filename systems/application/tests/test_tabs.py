"""Tab navigation through the composed Textual application."""

import asyncio
from contextlib import closing
import sqlite3

import pytest
from textual.widgets import Input, Static

from systems.application.app import SloonApp
from systems.application.session_switcher import SessionSwitcher
from systems.graph_ui import open_graph_ui
from systems.nodes import Nodes
from systems.storage import Storage
from systems.visualization import GraphViewport
from systems.visualization.impl import visualization


async def command(pilot, value):
    await pilot.press("colon")
    field = pilot.app.query_one("#node-command", Input)
    field.value = value
    await pilot.press("enter")


def tab_labels(app):
    return app.query_one("#tab-labels", Static).content


def test_independent_container_selection_scroll_and_sidebar(tmp_path):
    path = tmp_path / "home.sloon"
    with closing(Storage.initialize(path)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        group = nodes.create_node(type="container", title="Group", free_x="0", free_y="0")
        member = nodes.create_node(title="Member", container_id=str(group))
        far = nodes.create_node(title="Far", free_x="15", free_y="22")
        graph_ui.set_container_layout("", "free")
        graph_ui.select_node(group)
        app = SloonApp(nodes, graph_ui, path, connection)

        async def exercise():
            async with app.run_test(size=(72, 20)) as pilot:
                viewport = app.query_one(GraphViewport)
                sidebar = app.query_one("#control-sidebar")
                details = app.query_one("#selected-node-info", Static)
                await pilot.pause()
                viewport.scroll_to(25, 16, animate=False, immediate=True)
                await pilot.pause()
                assert viewport.scroll_position == (25, 16)
                await command(pilot, "tabnew")
                assert len(app.query(GraphViewport)) == 1
                labels = tab_labels(app)
                assert labels.plain == "1:home | 2:home"
                assert app.query_one("#tab-bar").size.height == 1
                active, = labels.spans
                assert str(active.style) == "reverse bold"
                assert labels.plain[active.start:active.end] == "2:home"
                assert (viewport.scroll_x, viewport.scroll_y) == (25, 16)
                assert app._tabs[0].workspace is app._tabs[1].workspace
                assert app._active_tab.navigation == ("", group)

                await pilot.press("tab", "g", "l")
                assert sidebar.display
                assert app._active_tab.navigation == (str(group), member)
                assert tab_labels(app) == labels
                assert f"SELECTED NODE  #{member}" in details.content.plain

                await pilot.press("1")
                assert app._active_tab.navigation == ("", group)
                assert (viewport.scroll_x, viewport.scroll_y) == (25, 16)
                assert sidebar.display
                assert f"SELECTED NODE  #{group}" in details.content.plain
                wide_origin = viewport.max_scroll_x
                viewport.scroll_to(wide_origin, 16, animate=False, immediate=True)
                await pilot.press("tab")
                assert not sidebar.display
                assert viewport.scroll_x < wide_origin
                assert viewport.scroll_position == (wide_origin, 16)
                await pilot.press("tab")
                assert viewport.scroll_x == wide_origin
                await pilot.press("tab", "2")
                assert app._active_tab.navigation == (str(group), member)
                assert not sidebar.display
                await pilot.press("tab")
                assert f"SELECTED NODE  #{member}" in details.content.plain

                await pilot.press("1", "slash", *str(far), "enter")
                assert app._active_tab.navigation == ("", far)
                await command(pilot, "tabclose")
                assert app._active_tab.navigation == (str(group), member)
                assert tab_labels(app).plain == "1:home"
                await command(pilot, "tabclose")
                assert len(app._tabs) == 1
                assert app._active_tab.navigation == (str(group), member)
                assert graph_ui.get_selected_node() == group
                assert graph_ui.get_active_container_id() == ""

        asyncio.run(exercise())


def test_workspace_paths_limit_close_and_keyboard_modes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    home_path = tmp_path / "home.sloon"
    other_path = tmp_path / "other workspace.sloon"
    with closing(Storage.initialize(home_path)) as home, closing(Storage.initialize(other_path)) as other:
        connection = home.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        graph_ui.select_node(nodes.create_node(title="Home"))
        other_nodes = Nodes(other.connection())
        other_group = other_nodes.create_node(type="container", title="Remote group")
        other_node = other_nodes.create_node(title="Other", container_id=str(other_group))
        other_ui = open_graph_ui(other.connection())
        other_ui.set_active_container_id(str(other_group))
        other_ui.select_node(other_node)
        invalid_path = tmp_path / "invalid.sloon"
        invalid_path.mkdir()
        (invalid_path / "workspace.db").write_text("invalid SQLite file")
        app = SloonApp(nodes, graph_ui, home_path, connection)
        monkeypatch.setattr("systems.application.session_switcher.list_workers", lambda **_: ())

        async def exercise():
            async with app.run_test(size=(42, 16)) as pilot:
                await pilot.press("1", "9", "0")
                assert app._active_index == 0
                for invalid in ("missing.sloon", ".hidden.sloon", "plain", "invalid.sloon"):
                    await command(pilot, f"tabnew {invalid}")
                    assert len(app._tabs) == 1
                    assert app._active_tab.workspace.path == home_path
                    status = app.query_one("#status", Static)
                    assert "Could not open tab" in status.content
                    assert status.has_class("status-error")

                await command(pilot, "tabnew other workspace.sloon")
                assert app._active_tab.workspace.path == other_path
                assert "Other" in app._graph._canvas.render().plain
                other_connection = app._active_tab.workspace.connection
                await pilot.press("t", "2", "1")
                assert app.query_one("#node-command", Input).value == "Other21"
                await pilot.press("enter")
                assert other_nodes.get(other_node, "title") == "Other21"
                assert nodes.get(1, "title") == "Home"

                await pilot.press("colon", "1", "2")
                assert app.query_one("#node-command", Input).value == "12"
                assert app._active_index == 1
                await pilot.press("escape", "slash", str(other_node))
                assert app.query_one("#node-command", Input).value == str(other_node)
                await pilot.press("enter")
                assert app._active_index == 1
                await pilot.press("s", "1")
                assert isinstance(app.screen, SessionSwitcher)
                assert app._active_index == 1
                await pilot.press("slash", "1", "2")
                assert app.screen.query_one(Input).value == "12"
                await pilot.press("escape", "escape")
                assert app._active_index == 1

                await pilot.press("1")
                other_nodes.set(other_group, "title", "Renamed remote group")
                await pilot.pause(0.25)
                assert tab_labels(app).plain == "1:home | 2:other workspace"
                assert "Home" in app._graph._canvas.render().plain
                await pilot.press("2")

                await command(pilot, "tabclose")
                assert app._active_index == 0
                with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
                    other_connection.execute("SELECT 1")
                for _ in range(8):
                    await command(pilot, "tabnew")
                assert len(app._tabs) == 9
                assert app._active_index == 8
                assert app.query_one("#tab-bar").scroll_x > 0
                await command(pilot, "tabnew")
                assert len(app._tabs) == 9
                assert "Cannot open more than 9 tabs" in app.query_one("#status", Static).content
                await pilot.press("1")
                assert app.query_one("#tab-bar").scroll_x == 0
                await command(pilot, "tabclose")
                assert len(app._tabs) == 8
                assert app._active_index == 0
                assert "9:home" not in tab_labels(app).plain

        asyncio.run(exercise())


def test_shared_and_external_changes_refresh_only_the_active_view(tmp_path, monkeypatch):
    path = tmp_path / "shared.sloon"
    with closing(Storage.initialize(path)) as storage, closing(Storage.open(path)) as external:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        group = nodes.create_node(type="container", title="Folder")
        first = nodes.create_node(title="First", container_id=str(group))
        second = nodes.create_node(title="Second", container_id=str(group))
        nodes.connect(first, second)
        graph_ui.set_active_container_id(str(group))
        graph_ui.select_node(first)
        app = SloonApp(nodes, graph_ui, path, connection)
        external_nodes = Nodes(external.connection())
        external_ui = open_graph_ui(external.connection())

        async def exercise():
            async with app.run_test() as pilot:
                await command(pilot, "tabnew")
                await pilot.press("l", "t", "3", "enter")
                assert nodes.get(second, "title") == "Second3"
                await command(pilot, "w22")
                await pilot.press("1", "tab")
                assert app._active_tab.navigation == (str(group), first)
                assert "Second3" in app._graph._canvas.render().plain
                assert app._graph._canvas._snapshot.node_width == 22

                reads = []
                original = visualization._read_dependency_state

                def record(nodes, graph_ui, *args):
                    reads.append(graph_ui)
                    return original(nodes, graph_ui, *args)

                monkeypatch.setattr(visualization, "_read_dependency_state", record)
                await pilot.press("1", "9")
                await pilot.pause(0.25)
                assert not reads

                with external_nodes.transaction():
                    external_nodes.set(group, "title", "Renamed")
                    external_nodes.set(first, "title", "Changed externally")
                    external_nodes.delete_property(second, "container_id")
                    third = external_nodes.create_node(title="New member", container_id=str(group))
                    external_nodes.disconnect(first, second)
                    external_nodes.connect(first, third)
                    external_ui.set_node_height(2)
                await pilot.pause(0.25)
                assert reads == [app._tabs[0].graph_ui]
                assert tab_labels(app).plain == "1:shared | 2:shared"
                snapshot = app._graph._canvas._snapshot
                assert set(snapshot.nodes) == {first, third}
                assert snapshot.edges == ((first, third),)
                assert snapshot.node_height == 2
                assert "Changed externally" in app.query_one("#selected-node-info", Static).content.plain

                await pilot.press("2")
                assert set(app._graph._canvas._snapshot.nodes) == {first, third}
                assert app._active_tab.navigation == (str(group), second)
                assert app._graph._canvas._snapshot.selected_node is None
                assert reads == [app._tabs[0].graph_ui, app._tabs[1].graph_ui]

        asyncio.run(exercise())


@pytest.mark.parametrize(("absolute", "delegated"), [(False, False), (True, True)])
def test_sloon_link_activates_target_and_preserves_original_view(
    tmp_path, monkeypatch, absolute, delegated,
):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "source.sloon"
    target = tmp_path / "target workspace.sloon"
    with closing(Storage.initialize(source)) as home, closing(Storage.initialize(target)) as other:
        connection = home.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        group = nodes.create_node(type="container", title="Links")
        if delegated:
            delegate = nodes.create_node(type="container", title="Delegate", container_id=str(group))
            fields = {"tags": "execute", "container_id": str(delegate)}
        else:
            fields = {"container_id": str(group)}
        parameter = str(target) if absolute else target.name
        link = nodes.create_node(
            type="sloon-link", title="Open target", param=f"  {parameter}\n", **fields,
        )
        selection = delegate if delegated else link
        graph_ui.set_active_container_id(str(group))
        graph_ui.select_node(selection)
        other_connection = other.connection()
        target_node = Nodes(other_connection).create_node(title="Target")
        open_graph_ui(other_connection).select_node(target_node)
        app = SloonApp(nodes, graph_ui, source, connection)

        async def exercise():
            async with app.run_test() as pilot:
                original = app._active_tab
                await pilot.press("enter")
                assert len(app._tabs) == 2
                assert app._active_tab.workspace.path == target
                assert app._active_tab.navigation == ("", target_node)
                assert tab_labels(app).plain == "1:source | 2:target workspace"
                assert app._tabs[0] is original
                await pilot.press("1")
                assert app._active_tab is original
                assert app._active_tab.navigation == (str(group), selection)
                assert nodes.get(link, "param") == f"  {parameter}\n"

        asyncio.run(exercise())


def test_sloon_link_errors_and_tab_limit_leave_existing_tabs_intact(tmp_path):
    source = tmp_path / "source.sloon"
    invalid_sqlite = tmp_path / "invalid.sloon"
    invalid_sqlite.mkdir()
    (invalid_sqlite / "workspace.db").write_text("invalid SQLite file")
    with closing(Storage.initialize(source)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        link = nodes.create_node(type="sloon-link", title="Workspace link")
        graph_ui.select_node(link)
        app = SloonApp(nodes, graph_ui, source, connection)

        async def exercise():
            async with app.run_test() as pilot:
                status = app.query_one("#status", Static)
                original = app._active_tab
                failures = {
                    "": "param must contain a .sloon path",
                    "wrong.txt": "param must contain a .sloon path",
                    str(tmp_path / "missing.sloon"): "storage directory does not exist",
                    str(tmp_path / ".hidden.sloon"): "must name a non-hidden .sloon directory",
                    str(invalid_sqlite): "workspace database is not valid SQLite",
                }
                for parameter, error in failures.items():
                    nodes.set(link, "param", parameter)
                    await pilot.press("enter")
                    assert status.content.startswith("Execution failed")
                    assert error in status.content
                    assert app._tabs == [original]
                    assert app._active_tab is original

                nodes.set(link, "param", str(source))
                for _ in range(8):
                    await pilot.press("enter")
                tabs = app._tabs.copy()
                active = app._active_tab
                assert len(tabs) == 9
                await pilot.press("enter")
                assert "Cannot open more than 9 tabs" in status.content
                assert status.content.startswith("Execution failed")
                assert app._tabs == tabs
                assert app._active_tab is active

        asyncio.run(exercise())


def test_column_widths_are_shared_by_tabs_and_scoped_by_container_and_layout(tmp_path):
    path = tmp_path / "widths.sloon"
    with closing(Storage.initialize(path)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        folder = nodes.create_node(type="container", title="Folder")
        first = nodes.create_node(container_id=str(folder), free_x="-2", free_y="0")
        second = nodes.create_node(container_id=str(folder), free_x="0", free_y="0")
        peer = nodes.create_node(container_id=str(folder), free_x="-2", free_y="1")
        nodes.connect(first, second)
        graph_ui.set_active_container_id(str(folder))
        graph_ui.select_node(first)
        app = SloonApp(nodes, graph_ui, path, connection)

        async def exercise():
            async with app.run_test() as pilot:
                canvas = app._graph._canvas
                baseline = canvas._snapshot
                assert baseline.rectangles[first].width == baseline.rectangles[peer].width == 12
                assert baseline.rectangles[second].x == 16

                await command(pilot, "tabnew")
                before = canvas._snapshot
                await command(pilot, "wc20")
                resized = canvas._snapshot
                assert resized.logical_layout == before.logical_layout
                assert resized.selected_node == first
                assert resized.rectangles[first].width == resized.rectangles[peer].width == 20
                assert resized.rectangles[second].x == 24
                assert canvas.render().plain.splitlines()[1][23] == "▶"
                await pilot.press("l")
                await command(pilot, "wc16")
                assert canvas._snapshot.selected_node == second

                await pilot.press("1")
                assert canvas._snapshot.selected_node == first
                assert canvas._snapshot.rectangles[first].width == 20
                assert canvas._snapshot.rectangles[second].width == 16
                await command(pilot, "w10")
                assert canvas._snapshot.rectangles[first].width == 20
                assert canvas._snapshot.rectangles[second].width == 16
                await command(pilot, "wc")
                assert canvas._snapshot.rectangles[first].width == 10
                assert canvas._snapshot.rectangles[second].width == 16
                await command(pilot, "wc3")
                await pilot.press("alt+left")
                await command(pilot, "wc2")
                assert canvas._snapshot.rectangles[first].width == 3
                await pilot.press("alt+right")
                assert canvas._snapshot.rectangles[first].width == 4

                await command(pilot, "layout free")
                before = canvas._snapshot
                assert before.rectangles[first].width == 10
                assert before.rectangles[second].x == 28
                await command(pilot, "wc18")
                resized = canvas._snapshot
                assert resized.logical_layout == before.logical_layout
                assert resized.selected_node == first
                assert resized.rectangles[first].width == resized.rectangles[peer].width == 18
                assert resized.rectangles[second].x == 36
                assert resized.free_routes[0].points == ((17, 0), (36, 0))
                await pilot.press("right")
                moved = canvas._snapshot
                assert moved.selected_node == first
                assert moved.rectangles[first].width == 10
                assert moved.rectangles[peer].width == 18
                assert nodes.get(first, "free_x") == "-1"
                await pilot.press("left")
                assert canvas._snapshot.rectangles[first].width == 18

                await command(pilot, "wc3")
                await pilot.press("alt+left")
                assert canvas._snapshot.rectangles[first].width == 8
                await pilot.press("alt+right")
                assert canvas._snapshot.rectangles[first].width == 9
                await pilot.press("q")
                assert canvas._snapshot.rectangles[folder].width == 10
                await command(pilot, "wc15")
                assert canvas._snapshot.rectangles[folder].width == 15
                await pilot.press("g")
                assert canvas._snapshot.selected_node is None
                await pilot.press("alt+right", "alt+left")
                assert graph_ui.get_column_widths(str(folder), "free") == {-2: 9}

        asyncio.run(exercise())

    with closing(Storage.open(path)) as storage:
        connection = storage.connection()
        graph_ui = open_graph_ui(connection)
        assert graph_ui.get_column_widths("", "mind-map") == {0: 15}
        assert graph_ui.get_column_widths(str(folder), "mind-map") == {0: 4, 1: 16}
        assert graph_ui.get_column_widths(str(folder), "free") == {-2: 9}
        assert graph_ui.get_column_widths("", "free") == {}
        restarted = SloonApp(Nodes(connection), graph_ui, path, connection)
        assert restarted._graph._canvas._snapshot.rectangles[first].width == 9
