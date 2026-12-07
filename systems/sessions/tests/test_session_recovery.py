"""Recovery and ownership regressions on private tmux sockets."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
from threading import Event
from unittest.mock import patch

import pytest

from systems.sessions import execute, kill, register_interface
from systems.sessions.impl.tmux import _Tmux
from systems.sessions.tests.test_embedded_sessions import fmt, interface, pane_ids, sessions, viewer, worker
from systems.sessions.tests.test_sessions_contract import SESSION, Tmux, eventually, tmux


SHELL = ("/bin/sh", "-i")


def set_caller(server, pane, monkeypatch):
    for key in ("TMUX", "TMUX_PANE"):
        monkeypatch.setenv(key, server.consumer_env(pane)[key])


@pytest.mark.parametrize("stage", ["new-session", "split-window", "publish"])
def test_interrupted_viewer_setup_is_recoverable(tmux, monkeypatch, tmp_path, stage):
    outer, _, control = interface(tmux, monkeypatch, "workspace")
    other, _, other_control = interface(tmux, monkeypatch, "other")
    tmux.execute(tmp_path, 1, SHELL, tmp_path)
    original = worker(tmux, SESSION)
    set_caller(tmux, control, monkeypatch)
    run = _Tmux.run
    set_window = _Tmux.set_window

    def stop_after_command(self, *args, **kwargs):
        result = run(self, *args, **kwargs)
        if args[0] == stage:
            raise KeyboardInterrupt
        return result

    def stop_before_publish(self, window, name, value):
        if name == "@sloon_view" and stage == "publish":
            raise KeyboardInterrupt
        return set_window(self, window, name, value)

    with monkeypatch.context() as fault:
        fault.setattr(_Tmux, "run", stop_after_command)
        fault.setattr(_Tmux, "set_window", stop_before_publish)
        with pytest.raises(KeyboardInterrupt):
            execute(tmp_path, 1, SHELL, tmp_path)

    tmux.execute(tmp_path, 2, SHELL, tmp_path)
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=other_control)
    assert worker(tmux, viewer(tmux, other)[0]) == original
    execute(tmp_path, 1, SHELL, tmp_path)
    session, pane = viewer(tmux, outer)
    assert worker(tmux, session) == original
    eventually(lambda: len(pane_ids(tmux, outer)) == 3)
    tmux.run("kill-window", "-t", outer)
    eventually(lambda: session not in sessions(tmux))
    assert len([name for name in tmux.run("list-sessions", "-F", "#{session_name}").splitlines()
                if name.startswith("sloon-view-")]) == 1


def test_repurposed_pane_is_preserved_when_viewer_is_recreated(tmux, monkeypatch, tmp_path):
    outer, _, control = interface(tmux, monkeypatch, "workspace")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    session, pane = viewer(tmux, outer)
    original = worker(tmux, session)
    tmux.run("respawn-pane", "-k", "-t", pane, "/bin/sleep", "60")
    eventually(lambda: session not in sessions(tmux))
    replacement_pid = fmt(tmux, pane, "#{pane_pid}")

    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)

    session, new_pane = viewer(tmux, outer)
    assert new_pane != pane
    assert fmt(tmux, pane, "#{pane_pid}") == replacement_pid
    assert fmt(tmux, pane, "#{pane_current_command}") == "sleep"
    assert worker(tmux, session) == original


def test_renamed_viewer_restores_owner_without_duplicating_worker(tmux, monkeypatch, tmp_path):
    outer, _, control = interface(tmux, monkeypatch, "workspace")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    session, _ = viewer(tmux, outer)
    identity = worker(tmux, session)
    tmux.run("rename-session", "-t", session, "renamed-viewer")
    tmux.run("kill-session", "-t", f"={SESSION}")

    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)

    assert worker(tmux, SESSION) == worker(tmux, session) == identity
    assert len(tmux.windows()) == 1


@pytest.mark.parametrize("after_spawn", [False, True])
def test_pending_worker_is_launched_once_after_respawn_failure(tmux, monkeypatch, tmp_path, after_spawn):
    outer, _, control = interface(tmux, monkeypatch, "workspace")
    set_caller(tmux, control, monkeypatch)
    real_run = _Tmux.run
    journal = tmp_path / "starts"
    command = ["/bin/sh", "-c", 'echo started >> "$1"; exit 7', "sh", str(journal)]

    def fail_respawn(self, *args, **kwargs):
        if args[0] == "respawn-pane":
            if after_spawn:
                real_run(self, *args, **kwargs)
            raise RuntimeError("interrupted bootstrap")
        return real_run(self, *args, **kwargs)

    with monkeypatch.context() as fault:
        fault.setattr(_Tmux, "run", fail_respawn)
        with pytest.raises(RuntimeError, match="interrupted bootstrap"):
            execute(tmp_path, 1, command, tmp_path)
    assert not viewer(tmux, outer)
    if after_spawn:
        eventually(journal.exists)
    else:
        assert not journal.exists()

    execute(tmp_path, 1, command, tmp_path)
    execute(tmp_path, 1, command, tmp_path)
    (window,) = tmux.windows()
    eventually(lambda: fmt(tmux, window, "#{pane_dead_status}") == "7")
    assert journal.read_text() == "started\n"


def test_abandoned_legacy_reservation_is_reaped_without_blocking_callers(tmux, monkeypatch, tmp_path):
    outer, _, control = interface(tmux, monkeypatch, "workspace")
    tmux.execute(tmp_path, 1, SHELL, tmp_path)
    identity = worker(tmux, SESSION)
    name = f"sloon-view-{outer[1:]}"
    session = tmux.run("new-session", "-d", "-t", SESSION, "-s", name, "-P", "-F", "#{session_id}")
    tmux.run("set-option", "-t", f"{session}:", "@sloon_view_window", outer)
    tmux.run("kill-window", "-t", outer)

    tmux.execute(tmp_path, 2, SHELL, tmp_path)

    assert session not in sessions(tmux)
    assert identity.split()[0] in tmux.windows()


def test_replaced_control_registration_uses_live_pane(tmux, monkeypatch):
    outer, visual, prior = interface(tmux, monkeypatch, "workspace")
    tmux.run("kill-pane", "-t", prior)
    replacement = tmux.run("split-window", "-dh", "-t", visual, "-P", "-F", "#{pane_id}", "/bin/sh")
    set_caller(tmux, replacement, monkeypatch)
    register_interface(replacement)
    assert fmt(tmux, outer, "#{@sloon_application_pane}") == replacement


@pytest.mark.parametrize("operation", [execute, kill])
def test_stale_tmux_pid_rejects_reused_pane_ids(tmux, monkeypatch, tmp_path, operation):
    prior = tmux.consumer_env("origin")
    tmux.run("kill-server")
    eventually(lambda: not tmux.run("list-sessions", check=False))
    tmux.new_session("replacement")
    current = tmux.consumer_env("replacement")
    assert prior["TMUX_PANE"] == current["TMUX_PANE"]
    for key in ("TMUX", "TMUX_PANE"):
        monkeypatch.setenv(key, prior[key])
    with pytest.raises(RuntimeError, match="server"):
        if operation is kill:
            kill(tmp_path, 1)
        else:
            execute(tmp_path, 1, SHELL, tmp_path)
    assert tmux.run("list-sessions", "-F", "#{session_name}") == "replacement"


def test_socket_lock_is_independent_and_times_out(tmux, monkeypatch):
    second = Tmux(Path(tmux.prefix[2]).with_name("other.sock"))
    second.new_session("other")
    try:
        set_caller(tmux, "origin", monkeypatch)
        first_conn = _Tmux()
        set_caller(second, "other", monkeypatch)
        second_conn = _Tmux()
        entered = Event()

        def run_second():
            with second_conn.serialized():
                entered.set()

        with ThreadPoolExecutor(max_workers=1) as pool, first_conn.serialized():
            future = pool.submit(run_second)
            assert entered.wait(1), "an unrelated socket blocked on the first socket's lock"
            future.result()
            with patch("systems.sessions.impl.tmux._LOCK_TIMEOUT", 0.02):
                with pytest.raises(RuntimeError, match="lock"):
                    with first_conn.serialized():
                        pytest.fail("the existing lock was not held")
    finally:
        second.run("kill-server", check=False)


def test_tmux_subprocess_timeout_is_reported(monkeypatch, tmux):
    set_caller(tmux, "origin", monkeypatch)
    conn = _Tmux()
    with patch("systems.sessions.impl.tmux._COMMAND_TIMEOUT", 0.1):
        with pytest.raises(RuntimeError, match="timed out") as error:
            conn.run("wait-for", "audit-command-that-never-finishes", optional=True)
    assert isinstance(error.value.__cause__, subprocess.TimeoutExpired)
