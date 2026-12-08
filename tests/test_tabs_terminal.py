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
    capture(tmux, app, "1 home.sloon")

    def enter_command(value):
        input_keys(terminal, b":")
        capture(tmux, app, "type <value>")
        input_keys(terminal, value.encode() + b"\r")

    enter_command(f"tabnew {other}")
    capture(tmux, app, "2 remote work.sloon")
    capture(tmux, app, "REMOTE work")
    assert pane_ids(tmux, window) == [app]
    assert fmt(tmux, window, "#{pane_id}") == app

    input_keys(terminal, b"\r")
    session, panel = eventually(lambda: viewer(tmux, window))
    capture(tmux, panel, "REMOTE-OUTPUT")
    remote = worker(tmux, session)
    assert fmt(tmux, window, "#{pane_id}") == app

    enter_command("tabclose")
    eventually(lambda: "2 remote work.sloon" not in tmux.run("capture-pane", "-p", "-t", app))
    capture(tmux, app, "LOCAL worker")
    assert viewer(tmux, window) == [session, panel]
    assert worker(tmux, session) == remote
    assert fmt(tmux, window, "#{pane_id}") == app

    enter_command("tabnew")
    capture(tmux, app, "2 home.sloon")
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
    capture(tmux, app, "2 home.sloon")
    assert viewer(tmux, window) == [session, panel]
    assert worker(tmux, session) == local

    enter_command(f"tabnew {other}")
    capture(tmux, app, "3 remote work.sloon")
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
