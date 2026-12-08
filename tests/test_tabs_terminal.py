"""Workspace tabs and the shared Session pane on an isolated tmux server."""

from contextlib import closing
import shlex
import sys

from systems.graph_ui import open_graph_ui
from systems.nodes import Nodes
from systems.sessions.tests.test_embedded_sessions import capture, fmt, input_keys, pane_ids, viewer, worker
from systems.sessions.tests.test_sessions_contract import ROOT, eventually, tmux
from systems.storage import Storage


def test_tabs_keep_workers_global_and_target_execution_by_workspace(tmux, tmp_path):
    home = tmp_path / "home.sloon"
    other = tmp_path / "remote work.sloon"
    for path, label in ((home, "LOCAL"), (other, "REMOTE")):
        with closing(Storage.initialize(path)) as storage:
            connection = storage.connection()
            nodes = Nodes(connection)
            node = nodes.create_node(
                type="cmd-session", title=f"{label} worker",
                param=f"/bin/sh -c 'echo {label}-OUTPUT; exec /bin/sh -i'",
            )
            assert node == 1
            graph_ui = open_graph_ui(connection)
            graph_ui.set_node_width(20)
            graph_ui.select_node(node)

    client = tmux.attach("origin")
    terminal = tmux.clients[-1]
    command = shlex.join([sys.executable, "-m", "sloon", "--workspace", str(home)])
    input_keys(terminal, f"cd {shlex.quote(str(ROOT))} && {command}\r".encode())
    window = fmt(tmux, "origin:", "#{window_id}")
    app, = pane_ids(tmux, window)
    capture(tmux, app, "1:home")

    def enter_command(value):
        input_keys(terminal, b":")
        capture(tmux, app, "type <value>")
        input_keys(terminal, value.encode() + b"\r")

    enter_command(f"tabnew {other}")
    capture(tmux, app, "1:home | 2:remote work")
    capture(tmux, app, "REMOTE work")
    assert pane_ids(tmux, window) == [app]
    assert fmt(tmux, window, "#{pane_id}") == app

    input_keys(terminal, b"\r")
    session, panel = eventually(lambda: viewer(tmux, window))
    capture(tmux, panel, "REMOTE-OUTPUT")
    remote = worker(tmux, session)
    assert fmt(tmux, window, "#{pane_id}") == app

    enter_command("tabclose")
    eventually(lambda: "2:remote work" not in tmux.run("capture-pane", "-p", "-t", app))
    capture(tmux, app, "LOCAL worker")
    assert viewer(tmux, window) == [session, panel]
    assert worker(tmux, session) == remote
    assert fmt(tmux, window, "#{pane_id}") == app

    enter_command("tabnew")
    capture(tmux, app, "1:home | 2:home")
    input_keys(terminal, b"1")
    assert viewer(tmux, window) == [session, panel]
    assert worker(tmux, session) == remote
    assert fmt(tmux, window, "#{pane_id}") == app

    input_keys(terminal, b"\r")
    capture(tmux, panel, "LOCAL-OUTPUT")
    local = worker(tmux, session)
    assert local != remote
    assert len(tmux.windows()) == 2

    input_keys(terminal, b"s")
    capture(tmux, app, "LOCAL worker")
    capture(tmux, app, "REMOTE worker")
    input_keys(terminal, b"2")
    capture(tmux, app, "Esc Close")
    input_keys(terminal, b"\x1b")
    eventually(lambda: "Esc Close" not in tmux.run("capture-pane", "-p", "-t", app))
    capture(tmux, app, "1:home | 2:home")
    assert viewer(tmux, window) == [session, panel]
    assert worker(tmux, session) == local

    enter_command(f"tabnew {other}")
    capture(tmux, app, "1:home | 2:home | 3:remote work")
    enter_command("kill")
    remote_window = remote.split()[0]
    eventually(lambda: remote_window not in tmux.windows())
    assert viewer(tmux, window) == [session, panel]
    assert worker(tmux, session) == local
    assert fmt(tmux, window, "#{pane_id}") == app

    input_keys(terminal, b"1")
    capture(tmux, app, "LOCAL worker")
    enter_command("kill")
    eventually(lambda: "sloon-sessions" not in tmux.run(
        "list-sessions", "-F", "#{session_name}",
    ).splitlines())
    eventually(lambda: pane_ids(tmux, window) == [app])
    assert fmt(tmux, window, "#{pane_id}") == app
    assert tmux.client_location(client) == "origin:home"


def test_sloon_link_opens_tab_in_same_application_with_worker_displayed(tmux, tmp_path):
    source = tmp_path / "source.sloon"
    target = tmp_path / "target workspace.sloon"
    with closing(Storage.initialize(source)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        session_node = nodes.create_node(
            type="cmd-session", title="Background worker",
            param="/bin/sh -c 'echo LINK-WORKER; exec /bin/sh -i'",
        )
        link = nodes.create_node(type="sloon-link", title="Open target", param=target.name)
        nodes.connect(session_node, link)
        graph_ui = open_graph_ui(connection)
        graph_ui.set_node_width(22)
        graph_ui.select_node(session_node)
    with closing(Storage.initialize(target)) as storage:
        connection = storage.connection()
        target_node = Nodes(connection).create_node(title="Destination")
        open_graph_ui(connection).select_node(target_node)

    client = tmux.attach("origin")
    terminal = tmux.clients[-1]
    command = shlex.join([sys.executable, str(ROOT / "sloon.py"), "--workspace", str(source)])
    input_keys(terminal, f"cd {shlex.quote(str(tmp_path))} && {command}\r".encode())
    window = fmt(tmux, "origin:", "#{window_id}")
    app, = pane_ids(tmux, window)
    capture(tmux, app, "1:source")
    app_pid = fmt(tmux, app, "#{pane_pid}")
    input_keys(terminal, b"\r")
    session, panel = eventually(lambda: viewer(tmux, window))
    capture(tmux, panel, "LINK-WORKER")
    original_worker = worker(tmux, session)
    original_windows = tmux.run("list-windows", "-a", "-F", "#{window_id}")
    original_panes = pane_ids(tmux, window)

    input_keys(terminal, b"\tl")
    capture(tmux, app, f"SELECTED NODE  #{link}")
    input_keys(terminal, b"\r")
    capture(tmux, app, "1:source | 2:target workspace")
    capture(tmux, app, "Destination")
    assert fmt(tmux, app, "#{pane_pid}") == app_pid
    assert tmux.run("list-windows", "-a", "-F", "#{window_id}") == original_windows
    assert pane_ids(tmux, window) == original_panes
    assert fmt(tmux, window, "#{pane_id}") == app
    assert tmux.client_location(client) == "origin:home"
    assert viewer(tmux, window) == [session, panel]
    assert worker(tmux, session) == original_worker

    input_keys(terminal, b"1")
    eventually(lambda: f"SELECTED NODE  #{link}" in tmux.run("capture-pane", "-p", "-t", app))
    assert worker(tmux, session) == original_worker


def test_column_width_shortcuts_use_actual_terminal_input(tmux, tmp_path):
    path = tmp_path / "widths.sloon"
    with closing(Storage.initialize(path)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        node = nodes.create_node(title="Width test")
        graph_ui = open_graph_ui(connection)
        graph_ui.select_node(node)

    tmux.attach("origin")
    terminal = tmux.clients[-1]
    command = shlex.join([sys.executable, "-m", "sloon", "--workspace", str(path)])
    input_keys(terminal, f"cd {shlex.quote(str(ROOT))} && {command}\r".encode())
    window = fmt(tmux, "origin:", "#{window_id}")
    app, = pane_ids(tmux, window)
    capture(tmux, app, "Width test")

    with closing(Storage.open(path)) as storage:
        graph_ui = open_graph_ui(storage.connection())
        input_keys(terminal, b"\x1b[1;3D")  # Alt+Left
        eventually(lambda: graph_ui.get_column_widths("", "mind-map") == {0: 11})
        input_keys(terminal, b"\x1b[1;3C")  # Alt+Right
        eventually(lambda: graph_ui.get_column_widths("", "mind-map") == {0: 12})
        assert Nodes(storage.connection()).get_all(node) == {"title": "Width test"}

        input_keys(terminal, b":")
        capture(tmux, app, "type <value>")
        input_keys(terminal, b"layout free\r")
        eventually(lambda: graph_ui.get_container_layout("") == "free")
        input_keys(terminal, b"\x1b[1;3C")
        eventually(lambda: graph_ui.get_column_widths("", "free") == {0: 13})
        input_keys(terminal, b"\x1b[1;3D")
        eventually(lambda: graph_ui.get_column_widths("", "free") == {0: 12})
        assert Nodes(storage.connection()).get(node, "free_x") == "0"
