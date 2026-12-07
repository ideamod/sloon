"""Outer workspace recovery and client attribution on private tmux servers."""
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys
from threading import Barrier

import pytest

from systems.sessions import open_workspace
from systems.sessions.impl import workspace
from systems.sessions.tests.test_embedded_sessions import fmt, pane_ids, viewer, worker
from systems.sessions.tests.test_session_recovery import set_caller
from systems.sessions.tests.test_sessions_contract import ROOT, eventually, tmux


APPLICATION = ("/bin/sleep", "301")


def test_interrupted_workspace_resumes_and_preserves_its_window(tmux, monkeypatch):
    client = tmux.attach("origin")
    set_caller(tmux, "origin", monkeypatch)
    def interrupt(*_args):
        raise KeyboardInterrupt

    with monkeypatch.context() as fault:
        fault.setattr(workspace, "_start_pane", interrupt)
        with pytest.raises(KeyboardInterrupt):
            open_workspace("/work/test.sloon", APPLICATION)
    window = fmt(tmux, "sloon-app:", "#{window_id}")
    assert len(pane_ids(tmux, window)) == 1
    assert tmux.client_location(client) == "origin:home"

    open_workspace("/work/test.sloon", APPLICATION)

    assert fmt(tmux, "sloon-app:", "#{window_id}") == window
    assert len(pane_ids(tmux, window)) == 1
    assert tmux.client_location(client) == "sloon-app:/work/test.sloon"
    control = fmt(tmux, window, "#{@sloon_application_pane}")
    assert fmt(tmux, control, "#{pane_dead}") == "0"


def test_reopen_restores_dead_and_missing_app_without_touching_viewer(tmux, monkeypatch, tmp_path):
    client = tmux.attach("origin")
    set_caller(tmux, "origin", monkeypatch)
    open_workspace("/work/test.sloon", APPLICATION)
    window = fmt(tmux, "sloon-app:", "#{window_id}")
    control = fmt(tmux, window, "#{@sloon_application_pane}")
    tmux.execute(tmp_path, 1, ["/bin/sh", "-i"], tmp_path, source=control)
    session, pane = viewer(tmux, window)
    identity = worker(tmux, session)
    control_pid = fmt(tmux, control, "#{pane_pid}")
    # Stop this test-owned workspace command without removing its pane.
    subprocess.run(["kill", "-KILL", control_pid], check=True)
    eventually(lambda: fmt(tmux, control, "#{pane_dead}") == "1")
    tmux.run("switch-client", "-c", client, "-t", "origin")

    open_workspace("/work/test.sloon", APPLICATION)

    assert fmt(tmux, control, "#{pane_dead}") == "0"
    assert fmt(tmux, control, "#{pane_pid}") != control_pid
    assert viewer(tmux, window) == [session, pane]
    tmux.run("kill-pane", "-t", control)
    tmux.run("switch-client", "-c", client, "-t", "origin")

    open_workspace("/work/test.sloon", APPLICATION)

    replacement = fmt(tmux, window, "#{@sloon_application_pane}")
    assert replacement != control
    assert fmt(tmux, window, "#{pane_id}") == replacement
    assert int(fmt(tmux, replacement, "#{pane_left}")) < int(fmt(tmux, pane, "#{pane_left}"))
    assert fmt(tmux, pane, "#{pane_height}") == fmt(tmux, window, "#{window_height}")
    assert worker(tmux, session) == identity
    assert viewer(tmux, window) == [session, pane]


def test_detached_origin_cannot_switch_nested_client(tmux, monkeypatch, tmp_path):
    client = tmux.attach("origin")
    set_caller(tmux, "origin", monkeypatch)
    open_workspace("/work/test.sloon", APPLICATION)
    window = fmt(tmux, "sloon-app:", "#{window_id}")
    control = fmt(tmux, window, "#{@sloon_application_pane}")
    tmux.execute(tmp_path, 1, ["/bin/sh", "-i"], tmp_path, source=control)
    session, pane = viewer(tmux, window)
    before = tmux.run("list-clients", "-F", "#{client_pid} #{session_id} #{window_id}")

    with pytest.raises(RuntimeError, match="calling tmux client"):
        open_workspace("/work/test.sloon", APPLICATION)

    assert tmux.client_location(client) == "sloon-app:/work/test.sloon"
    assert viewer(tmux, window) == [session, pane]
    assert tmux.run("list-clients", "-F", "#{client_pid} #{session_id} #{window_id}") == before


def test_concurrent_workspace_open_creates_one_window(tmux):
    tmux.new_session("second")
    for session in ("origin", "second"):
        tmux.attach(session)
    barrier = Barrier(2)
    script = (
        "import json, sys; from systems.sessions import open_workspace; "
        "open_workspace('/work/test.sloon', *json.loads(sys.argv[1]))"
    )

    def invoke(source):
        barrier.wait(timeout=5)
        result = subprocess.run(
            [sys.executable, "-c", script, json.dumps([APPLICATION])],
            cwd=ROOT, env=tmux.consumer_env(source), capture_output=True, text=True, timeout=15,
        )
        assert result.returncode == 0, result.stderr

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(invoke, ["origin", "second"]))

    assert tmux.run("list-windows", "-t", "sloon-app:", "-F", "#{window_name}") == "/work/test.sloon"
    window = fmt(tmux, "sloon-app:", "#{window_id}")
    assert len(pane_ids(tmux, window)) == 1


def test_ready_workspace_does_not_replace_a_live_foreign_pane(tmux, monkeypatch):
    client = tmux.attach("origin")
    set_caller(tmux, "origin", monkeypatch)
    open_workspace("/work/test.sloon", APPLICATION)
    window = fmt(tmux, "sloon-app:", "#{window_id}")
    pane = fmt(tmux, window, "#{@sloon_application_pane}")
    tmux.run("respawn-pane", "-k", "-t", pane, "/bin/sleep", "120")
    pid = fmt(tmux, pane, "#{pane_pid}")
    tmux.run("switch-client", "-c", client, "-t", "origin")

    with pytest.raises(RuntimeError, match="repurposed"):
        open_workspace("/work/test.sloon", APPLICATION)

    assert fmt(tmux, pane, "#{pane_pid}") == pid
    assert tmux.client_location(client) == "origin:home"


def test_legacy_workspace_is_preserved_and_workers_survive_migration(tmux, monkeypatch, tmp_path):
    client = tmux.attach("origin")
    set_caller(tmux, "origin", monkeypatch)
    name = "/work/legacy.sloon"
    tmux.run("new-session", "-d", "-s", "sloon-app", "-n", name, "/bin/sleep", "300")
    window = fmt(tmux, "sloon-app:", "#{window_id}")
    visual = fmt(tmux, window, "#{pane_id}")
    control = tmux.run("split-window", "-h", "-t", visual, "-P", "-F", "#{pane_id}", "/bin/sh")
    tmux.run("set-option", "-w", "-t", window, "@sloon_workspace", workspace._workspace_key(name))
    tmux.run("set-option", "-w", "-t", window, "@sloon_visual_pane", visual)
    tmux.run("set-option", "-w", "-t", window, "@sloon_control_pane", control)
    tmux.execute(tmp_path, 1, ["/bin/sh", "-i"], tmp_path, source=control)
    session, terminal = viewer(tmux, window)
    identity = worker(tmux, session)
    before = tmux.run("list-panes", "-t", window, "-F", "#{pane_id} #{pane_pid}")

    open_workspace(name, APPLICATION)

    assert tmux.client_location(client) == f"sloon-app:{name}"
    assert tmux.run("list-panes", "-t", window, "-F",
                    "#{pane_id} #{pane_pid}") == before
    assert viewer(tmux, window) == [session, terminal]
    assert worker(tmux, session) == identity
    origin = tmux.run("list-panes", "-t", "origin:", "-F", "#{pane_id} #{pane_pid}")
    tmux.run("switch-client", "-c", client, "-t", "origin")
    tmux.run("kill-window", "-t", window)

    open_workspace(name, APPLICATION)

    new_window = fmt(tmux, "sloon-app:", "#{window_id}")
    app, = pane_ids(tmux, new_window)
    assert new_window != window
    assert tmux.run("list-panes", "-t", "origin:", "-F", "#{pane_id} #{pane_pid}") == origin
    tmux.execute(tmp_path, 1, ["/bin/false"], tmp_path, source=app)
    new_session, new_terminal = viewer(tmux, new_window)
    assert worker(tmux, new_session) == identity
    assert fmt(tmux, new_terminal, "#{pane_height}") == fmt(tmux, new_window, "#{window_height}")
