"""Global session switching through an attached tmux terminal."""

from contextlib import closing
import shlex
import sys

from systems.graph_ui import open_graph_ui
from systems.nodes import Nodes
from systems.sessions.tests.test_embedded_sessions import capture, fmt, input_keys, pane_ids, viewer, worker
from systems.sessions.tests.test_sessions_contract import ROOT, eventually, tmux
from systems.storage import Storage


def test_switcher_attaches_existing_cross_workspace_workers_and_leaves_kill_scoped(tmux, tmp_path):
    home = tmp_path / "home.sloon"
    foreign = tmp_path / "other.sloon"
    with closing(Storage.initialize(home)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        graph_ui.set_node_width(22)
        enclosing = nodes.create_node(type="container", title="Home container")
        selected = nodes.create_node(type="container", title="Selected container", container_id=str(enclosing))
        delegate = nodes.create_node(type="cmd-session", title="Home delegate",
                                     tags="execute", container_id=str(selected))
        graph_ui.set_active_container_id(str(enclosing))
        graph_ui.select_node(selected)
    with closing(Storage.initialize(foreign)) as storage:
        nodes = Nodes(storage.connection())
        top = nodes.create_node(type="container", title="Operations")
        nested = nodes.create_node(type="container", title="Build team", container_id=str(top))
        exited = nodes.create_node(type="cmd-session", title="Finished job", container_id=str(nested))
        running = nodes.create_node(type="ai-runner", title="Live assistant", container_id=str(nested))

    shell = ("/bin/sh", "-i")
    tmux.execute(home, delegate, shell, tmp_path)
    tmux.execute(foreign, exited, ("/bin/sh", "-c", "echo FINISHED-OUTPUT; exit 7"), tmp_path)
    tmux.execute(foreign, running, ("/bin/sh", "-c", "echo LIVE-OUTPUT; exec /bin/sh -i"), tmp_path)
    dead = next(window for window, name in tmux.windows().items() if name.startswith(f"other-sloon-{exited}-"))
    live = next(window for window, name in tmux.windows().items() if name.startswith(f"other-sloon-{running}-"))
    local = next(window for window, name in tmux.windows().items() if name.startswith(f"home-sloon-{delegate}-"))
    eventually(lambda: tmux.dead(dead))
    dead_identity = fmt(tmux, dead, "#{pane_id} #{pane_pid} #{pane_dead_status}")
    before = (home / "workspace.db").read_bytes(), (foreign / "workspace.db").read_bytes()

    client = tmux.attach("origin")
    terminal = tmux.clients[-1]
    window = fmt(tmux, "origin:", "#{window_id}")
    app, = pane_ids(tmux, window)
    invoke = shlex.join([sys.executable, str(ROOT / "sloon.py"), str(home)])
    input_keys(terminal, f"{invoke}\r".encode())
    capture(tmux, app, "Selected container")
    assert not viewer(tmux, window)

    input_keys(terminal, b"s")
    capture(tmux, app, "Finished job")
    capture(tmux, app, "other.sloon › Operations › Build team")
    capture(tmux, app, "○ Finished job")
    capture(tmux, app, "● Live assistant")
    capture(tmux, app, "Home delegate")
    assert pane_ids(tmux, window) == [app]
    assert "Search sessions" not in tmux.run("capture-pane", "-p", "-t", app)
    input_keys(terminal, b"/")
    capture(tmux, app, "Search sessions")
    input_keys(terminal, b"bUILD")
    eventually(lambda: "Home delegate" not in tmux.run("capture-pane", "-p", "-t", app))
    input_keys(terminal, b"\r")
    capture(tmux, app, "/bUILD")
    assert pane_ids(tmux, window) == [app]

    input_keys(terminal, b"/jk")
    capture(tmux, app, "No matching sessions")
    input_keys(terminal, b"\x1b")
    capture(tmux, app, "/bUILD")
    capture(tmux, app, "Finished job")
    input_keys(terminal, b"jk")
    input_keys(terminal, b"\r")
    session, pane = eventually(lambda: viewer(tmux, window))
    capture(tmux, pane, "FINISHED-OUTPUT")
    assert worker(tmux, session).split()[0] == dead
    assert fmt(tmux, dead, "#{pane_id} #{pane_pid} #{pane_dead_status}") == dead_identity
    assert fmt(tmux, pane, "#{pane_height}") == fmt(tmux, window, "#{window_height}")
    assert int(fmt(tmux, pane, "#{pane_left}")) > int(fmt(tmux, app, "#{pane_left}"))
    assert fmt(tmux, window, "#{pane_id}") == app
    assert tmux.client_location(client) == "origin:home"
    assert "SELECTED NODE" not in tmux.run("capture-pane", "-p", "-t", app)

    input_keys(terminal, b"\t")
    capture(tmux, app, "SELECTED NODE")
    input_keys(terminal, b"s")
    capture(tmux, app, "Live assistant")
    input_keys(terminal, b"/live\r")
    capture(tmux, app, "/live")
    assert worker(tmux, session).split()[0] == dead
    input_keys(terminal, b"\r")
    capture(tmux, pane, "LIVE-OUTPUT")
    assert viewer(tmux, window) == [session, pane]
    assert worker(tmux, session).split()[0] == live
    capture(tmux, app, "SELECTED NODE")
    assert fmt(tmux, window, "#{pane_id}") == app

    input_keys(terminal, b"s/")
    capture(tmux, app, "Search sessions")
    input_keys(terminal, b"\x1b")
    capture(tmux, app, "Ctrl+x Kill")
    input_keys(terminal, b"\x1b")
    eventually(lambda: "Ctrl+x Kill" not in tmux.run("capture-pane", "-p", "-t", app))
    assert worker(tmux, session).split()[0] == live

    input_keys(terminal, b":")
    capture(tmux, app, "type <value>")
    input_keys(terminal, b"kill\r")
    eventually(lambda: local not in tmux.windows())
    assert set(tmux.windows()) == {dead, live}
    assert worker(tmux, session).split()[0] == live
    assert fmt(tmux, window, "#{pane_id}") == app
    input_keys(terminal, b"s")
    capture(tmux, app, "Ctrl+x Kill")
    input_keys(terminal, b"/build")
    capture(tmux, app, "Enter Apply")
    input_keys(terminal, b"\x1b[B")
    input_keys(terminal, b"\x18")
    assert set(tmux.windows()) == {dead, live}
    input_keys(terminal, b"\r")
    capture(tmux, app, "/build")
    input_keys(terminal, b"\x18")
    eventually(lambda: live not in tmux.windows())
    assert set(tmux.windows()) == {dead}
    assert pane_ids(tmux, window) == [app]
    capture(tmux, app, "Finished job")
    capture(tmux, app, "build")
    capture(tmux, app, "Ctrl+x Kill")
    assert fmt(tmux, window, "#{pane_id}") == app

    input_keys(terminal, b"\x18")
    capture(tmux, app, "No Sloon sessions")
    input_keys(terminal, b"\x18")
    capture(tmux, app, "No Sloon sessions")
    input_keys(terminal, b"\x1b")
    capture(tmux, app, "SELECTED NODE")
    assert fmt(tmux, window, "#{pane_id}") == app
    assert tmux.client_location(client) == "origin:home"

    with closing(Storage.open(home, read_only=True)) as storage:
        graph_ui = open_graph_ui(storage.connection())
        assert graph_ui.get_active_container_id() == str(enclosing)
        assert graph_ui.get_selected_node() == selected
    assert ((home / "workspace.db").read_bytes(), (foreign / "workspace.db").read_bytes()) == before
