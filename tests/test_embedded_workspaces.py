from contextlib import closing
import shlex
import subprocess
import sys

from systems.graph_ui import open_graph_ui
from systems.nodes import Nodes
from systems.sessions.tests.test_embedded_sessions import capture, fmt, input_keys, pane_ids, viewer, worker
from systems.sessions.tests.test_sessions_contract import ROOT, eventually, tmux
from systems.storage import Storage


def test_unified_workspace_and_sessions_in_real_panes(tmux, tmp_path):
    path = tmp_path / "sample.sloon"
    subprocess.run([sys.executable, str(ROOT / "sloon.py"), "init", "sample"],
                   cwd=tmp_path, check=True, capture_output=True)
    with closing(Storage.open(path)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        graph_ui.set_node_width(20)
        cmd = nodes.create_node(type="cmd-session", title="Command worker",
                                param="/bin/sh -c 'echo COMMAND-WORKER; exec /bin/sh -i'")
        ai = nodes.create_node(type="ai-runner", title="AI worker",
                               param="/bin/sh -c 'echo AI-WORKER; exec /bin/sh -i' {prompt}")
        container = nodes.create_node(type="container", title="Test container")
        member = nodes.create_node(type="cmd-session", title="Container member",
                                   container_id=str(container), tags="execute",
                                   param="/bin/sh -c 'echo DELEGATED-WORKER; exec /bin/sh -i'")
        nodes.connect(cmd, ai)
        graph_ui.select_node(cmd)

        client = tmux.attach("origin")
        terminal = tmux.clients[-1]
        script = (
            "from pathlib import Path; from types import SimpleNamespace; "
            "from systems.node_types.impl.types.sloon_link_tmux import node_type; "
            f"node_type.execute(SimpleNamespace(node_id=1, nodes=SimpleNamespace(get=lambda *a: {str(path)!r})))"
        )
        invoke = shlex.join([sys.executable, "-c", script])
        input_keys(terminal, f"cd {shlex.quote(str(ROOT))} && {invoke}\r".encode())
        eventually(lambda: (tmux.client_location(client) or "").startswith("sloon-app:"))
        window = fmt(tmux, "sloon-app:", "#{window_id}")
        app, = pane_ids(tmux, window)
        assert fmt(tmux, window, "#{pane_id}") == app
        assert not viewer(tmux, window)
        capture(tmux, app, "Command worker")
        assert "SELECTED NODE" not in tmux.run("capture-pane", "-p", "-t", app)
        input_keys(terminal, b"\r")
        session, panel = eventually(lambda: viewer(tmux, window))
        shell = worker(tmux, session)
        capture(tmux, panel, "COMMAND-WORKER")
        capture(tmux, app, "Executed selected node")
        assert fmt(tmux, window, "#{pane_id}") == app
        assert fmt(tmux, panel, "#{pane_height}") == fmt(tmux, window, "#{window_height}")
        assert int(fmt(tmux, panel, "#{pane_left}")) > int(fmt(tmux, app, "#{pane_left}"))

        input_keys(terminal, b"\t")
        capture(tmux, app, "SELECTED NODE")
        assert viewer(tmux, window) == [session, panel]
        assert worker(tmux, session) == shell
        input_keys(terminal, b"\t")
        eventually(lambda: "SELECTED NODE" not in tmux.run("capture-pane", "-p", "-t", app))
        assert viewer(tmux, window) == [session, panel]
        assert fmt(tmux, window, "#{pane_id}") == app
        tmux.run("kill-pane", "-t", panel)
        eventually(lambda: pane_ids(tmux, window) == [app])
        assert shell.split()[0] in tmux.windows()
        capture(tmux, app, "Command worker")
        input_keys(terminal, b"\r")
        session, panel = eventually(lambda: (view := viewer(tmux, window))
                                    and view[1] in pane_ids(tmux, window) and view)
        capture(tmux, panel, "COMMAND-WORKER")
        assert worker(tmux, session) == shell
        assert fmt(tmux, window, "#{pane_id}") == app

        input_keys(terminal, b"t")
        capture(tmux, app, "Command worker")
        input_keys(terminal, b" v2\r")
        eventually(lambda: nodes.get(cmd, "title") == "Command worker v2")
        capture(tmux, app, "Command worker v2")
        assert viewer(tmux, window) == [session, panel]

        input_keys(terminal, b"\t")
        capture(tmux, app, f"SELECTED NODE  #{cmd}")
        input_keys(terminal, b"l")
        capture(tmux, app, f"SELECTED NODE  #{ai}")
        assert worker(tmux, session) == shell
        input_keys(terminal, b"\r")
        eventually(lambda: fmt(tmux, f"{session}:", "#{window_name}").split("-")[-2] == str(ai))
        ai_worker = worker(tmux, session)
        capture(tmux, panel, "AI-WORKER")
        assert fmt(tmux, window, "#{pane_id}") == app

        input_keys(terminal, b"/")
        capture(tmux, app, "node ID or title")
        input_keys(terminal, f"{container}\r".encode())
        capture(tmux, app, f"SELECTED NODE  #{container}")
        input_keys(terminal, b"g")
        capture(tmux, app, "sample.sloon / Test container")
        assert worker(tmux, session) == ai_worker
        input_keys(terminal, b"q")
        capture(tmux, app, f"SELECTED NODE  #{container}")
        assert worker(tmux, session) == ai_worker
        input_keys(terminal, b"/")
        capture(tmux, app, "node ID or title")
        input_keys(terminal, f"{container}\r".encode())
        capture(tmux, app, f"SELECTED NODE  #{container}")
        input_keys(terminal, b"\r")
        eventually(lambda: fmt(tmux, f"{session}:", "#{window_name}").split("-")[-2] == str(member))
        capture(tmux, panel, "DELEGATED-WORKER")
        assert fmt(tmux, window, "#{pane_id}") == app
        assert len(tmux.windows()) == 3

        delegated_window = worker(tmux, session).split()[0]
        capture(tmux, app, f"SELECTED NODE  #{container}")
        input_keys(terminal, b":")
        capture(tmux, app, "type <value>")
        input_keys(terminal, b"kill\r")
        eventually(lambda: delegated_window not in tmux.windows())
        assert pane_ids(tmux, window) == [app]
        assert fmt(tmux, window, "#{pane_id}") == app
        capture(tmux, app, f"SELECTED NODE  #{container}")
        assert graph_ui.get_selected_node() == cmd
        assert graph_ui.get_active_container_id() == ""
        assert set(tmux.windows()) == {shell.split()[0], ai_worker.split()[0]}

        input_keys(terminal, b"\r")
        new_session, new_panel = eventually(
            lambda: (view := viewer(tmux, window)) and view[0] != session and view
        )
        capture(tmux, new_panel, "DELEGATED-WORKER")
        assert worker(tmux, new_session).split()[0] != delegated_window


def test_direct_workspace_app_registers_while_running(tmux, tmp_path):
    path = tmp_path / "direct.sloon"
    with closing(Storage.initialize(path)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
        graph_ui.set_node_width(18)
        node = nodes.create_node(type="cmd-session", title="Direct workspace",
                                 param="/bin/sh -c 'echo DIRECT-WORKER; exec /bin/sh -i'")
        graph_ui.select_node(node)

    client = tmux.attach("origin")
    terminal = tmux.clients[-1]
    window = fmt(tmux, "origin:", "#{window_id}")
    app, = pane_ids(tmux, window)
    invoke = shlex.join([sys.executable, str(ROOT / "sloon.py"), str(path)])
    input_keys(terminal, f"{invoke}\r".encode())
    capture(tmux, app, "Direct workspace")
    assert fmt(tmux, window, "#{@sloon_application_pane}") == app

    input_keys(terminal, b"\r")
    session, panel = eventually(lambda: viewer(tmux, window))
    capture(tmux, panel, "DIRECT-WORKER")
    assert fmt(tmux, window, "#{pane_id}") == app
    assert fmt(tmux, panel, "#{pane_height}") == fmt(tmux, window, "#{window_height}")
    assert int(fmt(tmux, panel, "#{pane_left}")) > int(fmt(tmux, app, "#{pane_left}"))
    identity = worker(tmux, session)
    assert tmux.client_location(client) == "origin:home"

    input_keys(terminal, b"\x03")
    eventually(lambda: not fmt(tmux, window, "#{@sloon_application_pane}"))
    assert worker(tmux, session) == identity
