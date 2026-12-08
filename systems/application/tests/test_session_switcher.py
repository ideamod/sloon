"""The switcher reads metadata once and keeps graph operations isolated."""

import asyncio
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import pytest
from textual.widgets import Input, OptionList, Static

from systems.application import app as application, session_switcher
from systems.application.session_switcher import SessionSwitcher, resolve_entries
from systems.graph_ui import open_graph_ui
from systems.nodes import Nodes
from systems.sessions import Worker
from systems.storage import Storage


def _worker(path: Path | None, node: int = 1, *, running: bool = True) -> Worker:
    return Worker(path, path.name if path else "legacy-workspace", node, running,
                  Path("/tmp/tmux"), "1", f"worker-{node}", "", f"@{node}", f"%{node}", str(node))


def test_metadata_reads_current_nested_titles_and_falls_back_without_writes(tmp_path, monkeypatch):
    path = tmp_path / "project.sloon"
    with closing(Storage.initialize(path)) as storage:
        nodes = Nodes(storage.connection())
        top = nodes.create_node(type="container", title="Top")
        nested = nodes.create_node(type="container", title="Nested", container_id=str(top))
        first = nodes.create_node(title="First", container_id=str(nested))
        second = nodes.create_node(title="Second", container_id=str(nested))
        nodes.set(first, "title", "Current title")
    broken = tmp_path / "unavailable.sloon"
    with closing(Storage.initialize(broken)):
        pass
    db = path / "workspace.db"
    unavailable = broken / "workspace.db"
    before = db.read_bytes(), unavailable.read_bytes()
    opened = Mock(wraps=Storage.open)
    monkeypatch.setattr(Storage, "open", opened)

    entries = resolve_entries([
        _worker(path, first), _worker(path, second, running=False), _worker(path, 999),
        _worker(tmp_path / "missing.sloon"), _worker(broken), _worker(None, 12),
    ])

    assert [(entry.title, entry.containers) for entry in entries] == [
        ("Current title", ("Top", "Nested")), ("Second", ("Top", "Nested")), ("Node #999", ()),
        ("Node #1", ()), ("Node #1", ()), ("Node #12", ()),
    ]
    assert entries[0].render().plain.startswith("● Current title")
    assert entries[1].render().plain.startswith("○ Second")
    assert entries[-1].worker.workspace_name == "legacy-workspace"
    assert opened.call_count == 3
    assert all(call.kwargs == {"read_only": True} for call in opened.call_args_list)
    assert (db.read_bytes(), unavailable.read_bytes()) == before
    assert not (tmp_path / "missing.sloon").exists()


@pytest.mark.parametrize("sidebar_open", [False, True])
def test_modal_search_navigation_and_attachment_preserve_graph_state(tmp_path, monkeypatch, sidebar_open):
    workspace = tmp_path / "home.sloon"
    other = tmp_path / "work.sloon"
    with closing(Storage.initialize(workspace)) as storage, closing(Storage.initialize(other)) as foreign:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        container = nodes.create_node(type="container", title="Workspace container")
        selected = nodes.create_node(title="Selected", container_id=str(container))
        graph_ui.select_node(selected)
        graph_ui.set_active_container_id(str(container))
        foreign_nodes = Nodes(foreign.connection())
        parent = foreign_nodes.create_node(type="container", title="External")
        first = foreign_nodes.create_node(title="Alpha live", container_id=str(parent))
        second = foreign_nodes.create_node(title="Beta exited", container_id=str(parent))
        workers = (_worker(other, first), _worker(other, second, running=False))
        discovery = Mock(return_value=workers)
        metadata = Mock(wraps=resolve_entries)
        attach = Mock()
        monkeypatch.setattr(session_switcher, "list_workers", discovery)
        monkeypatch.setattr(session_switcher, "resolve_entries", metadata)
        monkeypatch.setattr(session_switcher, "attach_worker", attach)
        app = application.SloonApp(nodes, graph_ui, workspace, connection)
        before = (workspace / "workspace.db").read_bytes()
        foreign_before = (other / "workspace.db").read_bytes()

        async def exercise():
            async with app.run_test() as pilot:
                sidebar = app.query_one("#control-sidebar")
                if sidebar_open:
                    await pilot.press("tab")
                assert sidebar.display == sidebar_open
                await pilot.press("t", "s")
                assert app.query_one("#node-command", Input).value == "Selecteds"
                await pilot.press("escape")
                discovery.assert_not_called()

                await pilot.press("s")
                assert isinstance(app.screen, SessionSwitcher)
                options = app.screen.query_one(OptionList)
                assert options.option_count == 2
                assert options.highlighted == 0
                query = app.screen.query_one(Input)
                assert not query.display and options.has_focus
                await pilot.press("j")
                assert options.highlighted == 1
                await pilot.press("k")
                assert options.highlighted == 0
                await pilot.press("down")
                assert options.highlighted == 1
                await pilot.press("up")
                assert options.highlighted == 0
                await pilot.press("slash", *"beta", "space", *"external", "space", *"WORK")
                assert options.option_count == 1
                assert "Beta exited" in options.highlighted_option.prompt.plain
                await pilot.press("enter")
                attach.assert_not_called()
                assert not query.display and options.has_focus
                await pilot.press("enter")
                attach.assert_called_once_with(workers[1])
                assert not app.screen.is_modal
                assert app.screen.focused is None
                assert sidebar.display == sidebar_open
                discovery.assert_called_once_with(known_workspaces=(workspace,))
                metadata.assert_called_once_with(workers)

        asyncio.run(exercise())
        assert graph_ui.get_selected_node() == selected
        assert graph_ui.get_active_container_id() == str(container)
        assert (workspace / "workspace.db").read_bytes() == before
        assert (other / "workspace.db").read_bytes() == foreign_before


def test_empty_no_matches_and_attachment_failure_keep_modal_safe(tmp_path, monkeypatch):
    workspace = tmp_path / "home.sloon"
    with closing(Storage.initialize(workspace)) as storage:
        conn = storage.connection()
        nodes = Nodes(conn)
        app = application.SloonApp(nodes, open_graph_ui(conn), workspace, conn)
        discovery = Mock(side_effect=[(), (_worker(None),)])
        attach = Mock(side_effect=RuntimeError("Worker disappeared"))
        monkeypatch.setattr(session_switcher, "list_workers", discovery)
        monkeypatch.setattr(session_switcher, "attach_worker", attach)

        async def exercise():
            async with app.run_test() as pilot:
                await pilot.press("s")
                message = app.screen.query_one("#session-message", Static)
                assert message.content == "No Sloon sessions"
                await pilot.press("enter", "escape")
                assert not app.screen.is_modal
                attach.assert_not_called()

                await pilot.press("s", "slash", *"unmatched")
                assert isinstance(app.screen, SessionSwitcher)
                message = app.screen.query_one("#session-message", Static)
                assert message.content == "No matching sessions"
                await pilot.press("enter")
                attach.assert_not_called()
                await pilot.press("slash", *(["backspace"] * len("unmatched")), "enter", "enter")
                assert message.content == "Worker disappeared"
                assert app.screen.is_modal
                await pilot.press("escape")
                assert not app.screen.is_modal
                assert discovery.call_count == 2

        asyncio.run(exercise())


def test_repeated_kills_preserve_filter_and_nearest_entry(tmp_path, monkeypatch):
    workspace = tmp_path / "home.sloon"
    other = tmp_path / "other.sloon"
    foreign = tuple(_worker(other, node, running=node != 3) for node in range(1, 4))
    home = _worker(workspace, 4)
    discovery = Mock(side_effect=[
        (*foreign, home), (foreign[0], foreign[2], home), (foreign[0], home), (home,), (),
    ])
    terminate = Mock()
    monkeypatch.setattr(session_switcher, "list_workers", discovery)
    monkeypatch.setattr(session_switcher, "kill_worker", terminate)
    with closing(Storage.initialize(workspace)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        container = nodes.create_node(type="container", title="Container")
        selected = nodes.create_node(title="Selected", container_id=str(container))
        graph_ui.select_node(selected)
        graph_ui.set_active_container_id(str(container))
        app = application.SloonApp(nodes, graph_ui, workspace, connection)
        before = (workspace / "workspace.db").read_bytes()

        async def exercise():
            async with app.run_test() as pilot:
                sidebar = app.query_one("#control-sidebar")
                await pilot.press("tab", "s", "slash", *"other", "enter", "j")
                modal = app.screen
                query = modal.query_one(Input)
                options = modal.query_one(OptionList)
                message = modal.query_one("#session-message", Static)
                hints = modal.query_one("#session-hints", Static)
                assert "Ctrl+x Kill" in hints.content
                assert options.highlighted == 1

                await pilot.press("ctrl+x")
                assert modal is app.screen
                assert query.value == "other" and not query.display and options.has_focus
                assert options.highlighted == 1
                assert "Node #3" in options.highlighted_option.prompt.plain

                await pilot.press("ctrl+x")
                assert options.highlighted == 0
                assert "Node #1" in options.highlighted_option.prompt.plain

                await pilot.press("ctrl+x", "ctrl+x")
                assert options.highlighted is None
                assert message.content == "No matching sessions"
                assert discovery.call_count == 4

                await pilot.press("slash", *(["backspace"] * len("other")), "enter")
                await pilot.press("ctrl+x", "ctrl+x")
                assert not query.display and not query.has_focus
                assert message.content == "No Sloon sessions"
                assert options.highlighted is None
                assert sidebar.display
                assert modal is app.screen

                await pilot.press("escape")
                assert app.screen.focused is None
                assert sidebar.display

        asyncio.run(exercise())
        assert [call.args[0] for call in terminate.call_args_list] == [foreign[1], foreign[2], foreign[0], home]
        assert discovery.call_count == 5
        assert graph_ui.get_selected_node() == selected
        assert graph_ui.get_active_container_id() == str(container)
        assert (workspace / "workspace.db").read_bytes() == before


def test_kill_and_refresh_failures_leave_the_switcher_usable(tmp_path, monkeypatch):
    workspace = tmp_path / "home.sloon"
    workers = (_worker(None, 1), _worker(None, 2))
    discovery = Mock(side_effect=[workers, RuntimeError("Inventory unavailable"), ()])
    terminate = Mock(side_effect=[RuntimeError("Worker disappeared"), None, None])
    monkeypatch.setattr(session_switcher, "list_workers", discovery)
    monkeypatch.setattr(session_switcher, "kill_worker", terminate)

    async def exercise():
        app = application.SloonApp(Nodes(connection), open_graph_ui(connection), workspace, connection)
        async with app.run_test() as pilot:
            await pilot.press("s", "ctrl+x")
            message = app.screen.query_one("#session-message", Static)
            assert message.content == "Worker disappeared"
            assert discovery.call_count == 1
            await pilot.press("down", "ctrl+x")
            assert message.content == "Could not list sessions: Inventory unavailable"
            assert app.screen.query_one(OptionList).option_count == 1
            await pilot.press("ctrl+x")
            assert message.content == "No Sloon sessions"
            assert app.screen.is_modal

    with closing(Storage.initialize(workspace)) as storage:
        connection = storage.connection()
        asyncio.run(exercise())
    assert [call.args[0] for call in terminate.call_args_list] == [workers[0], workers[1], workers[0]]


def test_search_can_be_edited_accepted_and_cancelled_without_opening_or_killing(tmp_path, monkeypatch):
    workspace = tmp_path / "home.sloon"
    workers = tuple(_worker(workspace, node) for node in range(1, 4))
    titles = ("Task JK", "Task backup", "Other")
    entries = [session_switcher.SessionEntry(worker, title) for worker, title in zip(workers, titles)]
    discover = Mock(return_value=workers)
    attach, terminate = Mock(), Mock()
    monkeypatch.setattr(session_switcher, "list_workers", discover)
    monkeypatch.setattr(session_switcher, "resolve_entries", Mock(return_value=entries))
    monkeypatch.setattr(session_switcher, "attach_worker", attach)
    monkeypatch.setattr(session_switcher, "kill_worker", terminate)

    async def exercise():
        app = application.SloonApp(Nodes(connection), open_graph_ui(connection), workspace, connection)
        async with app.run_test() as pilot:
            await pilot.press("s", "j", "slash")
            modal = app.screen
            options = modal.query_one(OptionList)
            query = modal.query_one(Input)
            active_filter = modal.query_one("#session-filter", Static)
            hints = modal.query_one("#session-hints", Static)
            assert query.display and query.has_focus
            assert hints.content == "Enter Apply  Esc Cancel"
            await pilot.press(*"task")
            assert options.option_count == 2
            assert options.highlighted == 1
            await pilot.press("up")
            assert options.highlighted == 0
            await pilot.press("down")
            assert options.highlighted == 1
            await pilot.press("ctrl+x")
            terminate.assert_not_called()
            assert query.value == "task"
            await pilot.press("enter")
            assert modal is app.screen
            assert not query.display and options.has_focus
            assert active_filter.display and active_filter.content == "/task"
            assert "Ctrl+x Kill" in hints.content
            assert options.highlighted == 1
            attach.assert_not_called()

            await pilot.press("slash", "space", "j", "k")
            assert query.value == "task jk"
            assert not active_filter.display
            assert options.option_count == 1
            assert "Task JK" in options.highlighted_option.prompt.plain
            await pilot.press("z")
            assert options.option_count == 0
            assert query.has_focus
            await pilot.press("escape")
            assert modal is app.screen
            assert active_filter.display and active_filter.content == "/task"
            assert options.option_count == 2
            assert options.highlighted == 1
            assert not query.display and options.has_focus

            await pilot.press("slash", *(["backspace"] * len("task")), "enter")
            assert options.option_count == 3
            assert options.highlighted == 1
            assert not active_filter.display
            assert not query.display and options.has_focus
            await pilot.press("escape")
            assert not app.screen.is_modal
            assert app.screen.focused is None

    with closing(Storage.initialize(workspace)) as storage:
        connection = storage.connection()
        asyncio.run(exercise())
    attach.assert_not_called()
    terminate.assert_not_called()
    discover.assert_called_once_with(known_workspaces=(workspace,))
