from contextlib import closing
import shlex
import subprocess
import sys

from systems.graph_ui import open_graph_ui
from systems.nodes import Nodes
from systems.sessions.tests.test_embedded_sessions import capture, fmt, input_keys, pane_ids, viewer, worker
from systems.sessions.tests.test_sessions_contract import ROOT, eventually, tmux
from systems.storage import Storage


def test_workspace_launcher_and_control_in_real_panes(tmux, tmp_path):
    path = tmp_path / "sample.sloon"
    subprocess.run([sys.executable, str(ROOT / "sloon.py"), "init", "sample"],
                   cwd=tmp_path, check=True, capture_output=True)
    with closing(Storage.open(path)) as storage:
        connection = storage.connection()
        nodes = Nodes(connection)
        graph_ui = open_graph_ui(connection)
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
        visual, control = pane_ids(tmux, window)
        assert fmt(tmux, window, "#{pane_id}") == control
        assert not viewer(tmux, window)
        capture(tmux, control, "Command worker")
        input_keys(terminal, b"\r")
        session, panel = eventually(lambda: viewer(tmux, window))
        shell = worker(tmux, session)
        capture(tmux, panel, "COMMAND-WORKER")
        capture(tmux, control, "Executed selected node")
        assert fmt(tmux, window, "#{pane_id}") == control
        assert fmt(tmux, visual, "#{pane_height}") == fmt(tmux, window, "#{window_height}")

        input_keys(terminal, b"l")
        eventually(lambda: graph_ui.get_selected_node() == ai)
        assert worker(tmux, session) == shell
        input_keys(terminal, b"\r")
        eventually(lambda: fmt(tmux, f"{session}:", "#{window_name}").split("-")[-2] == str(ai))
        ai_worker = worker(tmux, session)
        capture(tmux, panel, "AI-WORKER")
        assert fmt(tmux, window, "#{pane_id}") == control

        input_keys(terminal, b"/")
        capture(tmux, control, "node ID or title")
        input_keys(terminal, f"{container}\r".encode())
        eventually(lambda: graph_ui.get_selected_node() == container)
        input_keys(terminal, b"g")
        eventually(lambda: graph_ui.get_active_container_id() == str(container))
        assert worker(tmux, session) == ai_worker
        input_keys(terminal, b"q")
        eventually(lambda: graph_ui.get_active_container_id() == "")
        assert worker(tmux, session) == ai_worker
        input_keys(terminal, b"/")
        capture(tmux, control, "node ID or title")
        input_keys(terminal, f"{container}\r".encode())
        eventually(lambda: graph_ui.get_selected_node() == container)
        input_keys(terminal, b"\r")
        eventually(lambda: fmt(tmux, f"{session}:", "#{window_name}").split("-")[-2] == str(member))
        capture(tmux, panel, "DELEGATED-WORKER")
        assert fmt(tmux, window, "#{pane_id}") == control
        assert len(tmux.windows()) == 3

        delegated_window = worker(tmux, session).split()[0]
        assert graph_ui.get_selected_node() == container
        input_keys(terminal, b":")
        capture(tmux, control, "type <value>")
        input_keys(terminal, b"kill\r")
        eventually(lambda: delegated_window not in tmux.windows())
        assert set(pane_ids(tmux, window)) == {visual, control}
        assert fmt(tmux, window, "#{pane_id}") == control
        assert graph_ui.get_selected_node() == container
        assert graph_ui.get_active_container_id() == ""
        assert set(tmux.windows()) == {shell.split()[0], ai_worker.split()[0]}

        input_keys(terminal, b"\r")
        new_session, new_panel = eventually(
            lambda: (view := viewer(tmux, window)) and view[0] != session and view
        )
        capture(tmux, new_panel, "DELEGATED-WORKER")
        assert worker(tmux, new_session).split()[0] != delegated_window
