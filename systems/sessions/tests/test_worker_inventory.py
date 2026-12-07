"""Global worker inventory and attachment on private tmux servers."""

import hashlib
import os

import pytest

from systems.sessions import attach_worker, kill_worker, list_workers
from systems.sessions.impl.tmux import _Tmux
from systems.sessions.tests.test_embedded_sessions import fmt, interface, pane_ids, viewer, worker
from systems.sessions.tests.test_session_recovery import set_caller
from systems.sessions.tests.test_sessions_contract import SESSION, eventually, tmux


SHELL = ("/bin/sh", "-i")


def test_read_only_inventory_deduplicates_views_and_excludes_other_resources(tmux, monkeypatch, tmp_path):
    first, _, first_app = interface(tmux, monkeypatch, "first")
    second, _, second_app = interface(tmux, monkeypatch, "second")
    alpha = tmp_path / "alpha workspace.sloon"
    beta = tmp_path / "βeta workspace.sloon"
    tmux.execute(alpha, 4, SHELL, tmp_path, source=first_app)
    tmux.execute(alpha, 4, SHELL, tmp_path, source=second_app)
    first_view, _ = viewer(tmux, first)
    second_view, _ = viewer(tmux, second)
    assert worker(tmux, first_view) == worker(tmux, second_view)

    tmux.execute(beta, 9, ("/bin/sh", "-c", "exit 7"), tmp_path)
    (exited,) = [window for window in tmux.windows() if window != worker(tmux, first_view).split()[0]]
    eventually(lambda: tmux.dead(exited))
    tmux.run("new-window", "-d", "-t", "origin:", "-n", tmux.windows()[exited], "/bin/sh")
    tmux.run("new-window", "-d", "-t", f"={SESSION}:", "-n", "unrelated", "/bin/sh")

    set_caller(tmux, first_app, monkeypatch)
    before = tmux.run("list-panes", "-a", "-F", "#{session_id} #{window_id} #{pane_id} #{pane_pid}")
    commands = []
    run = _Tmux.run

    def audit(self, *args, **kwargs):
        commands.append(args[0])
        return run(self, *args, **kwargs)

    monkeypatch.setattr(_Tmux, "run", audit)
    entries = list_workers()
    assert [(entry.workspace_path, entry.node_id, entry.running) for entry in entries] == [
        (alpha.resolve(), 4, True), (beta.resolve(), 9, False),
    ]
    assert commands.count("list-panes") == commands.count("list-sessions") == 1
    assert set(commands) == {"display-message", "list-panes", "list-sessions"}
    assert tmux.run("list-panes", "-a", "-F", "#{session_id} #{window_id} #{pane_id} #{pane_pid}") == before
    assert worker(tmux, first_view) == worker(tmux, second_view)


def test_attachment_reuses_pane_and_worker_and_recovers_verified_owner(tmux, monkeypatch, tmp_path):
    first, _, first_app = interface(tmux, monkeypatch, "first")
    peer, _, peer_app = interface(tmux, monkeypatch, "peer")
    tmux.execute(tmp_path / "other.sloon", 1, SHELL, tmp_path, source=peer_app)
    peer_view, _ = viewer(tmux, peer)
    identity = worker(tmux, peer_view)
    tmux.execute(tmp_path / "exited.sloon", 2, ("/bin/sh", "-c", "exit 7"), tmp_path)
    dead_window = next(window for window in tmux.windows() if window != identity.split()[0])
    eventually(lambda: tmux.dead(dead_window))
    dead_pane = fmt(tmux, dead_window, "#{pane_id} #{pane_pid} #{pane_dead_status}")
    tmux.run("rename-session", "-t", peer_view, "renamed-viewer")
    tmux.run("kill-session", "-t", f"={SESSION}")

    set_caller(tmux, first_app, monkeypatch)
    exited, running = list_workers()
    assert SESSION not in tmux.run("list-sessions", "-F", "#{session_name}").splitlines()
    assert not viewer(tmux, first)
    attach_worker(exited)
    session, pane = viewer(tmux, first)
    assert fmt(tmux, pane, "#{pane_height}") == fmt(tmux, first, "#{window_height}")
    assert int(fmt(tmux, pane, "#{pane_left}")) > int(fmt(tmux, first_app, "#{pane_left}"))
    assert fmt(tmux, first, "#{pane_id}") == first_app
    assert worker(tmux, session).split()[0] == dead_window
    assert fmt(tmux, dead_window, "#{pane_id} #{pane_pid} #{pane_dead_status}") == dead_pane
    assert worker(tmux, peer_view) == identity

    attach_worker(running)

    assert viewer(tmux, first) == [session, pane]
    assert worker(tmux, session) == identity
    assert fmt(tmux, first, "#{pane_id}") == first_app
    tmux.run("kill-pane", "-t", pane)
    attach_worker(exited)
    new_view, new_pane = viewer(tmux, first)
    assert new_pane != pane
    assert worker(tmux, new_view).split()[0] == dead_window


@pytest.mark.parametrize("operation", [attach_worker, kill_worker])
def test_disappeared_or_relaunched_worker_is_rejected(tmux, monkeypatch, tmp_path, operation):
    window, prior, app = interface(tmux, monkeypatch, "workspace")
    workspace = tmp_path / "test.sloon"
    tmux.execute(workspace, 1, SHELL, tmp_path)
    set_caller(tmux, app, monkeypatch)
    (original,) = list_workers()
    tmux.kill(workspace, 1)

    with pytest.raises(RuntimeError, match="no longer available"):
        operation(original)
    assert list_workers() == ()
    assert pane_ids(tmux, window) == [prior, app]
    assert not viewer(tmux, window)

    tmux.execute(workspace, 1, SHELL, tmp_path)
    replacement = list_workers()
    with pytest.raises(RuntimeError, match="no longer available"):
        operation(original)
    assert list_workers() == replacement
    assert not viewer(tmux, window)


def test_legacy_identity_fallback_and_unlaunched_bootstrap(tmux, monkeypatch, tmp_path):
    workspace = tmp_path / "legacy.sloon"
    digest = hashlib.sha256(os.fsencode(workspace.resolve())).hexdigest()
    name = f"legacy-sloon-12-{digest}"
    tmux.run("new-session", "-d", "-s", SESSION, "-n", name, *SHELL)
    tmux.run("set-option", "-w", "-t", f"={SESSION}:", "remain-on-exit", "on")
    set_caller(tmux, "origin", monkeypatch)
    from systems.sessions.impl import tmux as implementation

    implementation._prepare_worker(_Tmux(), "new-sloon-42-" + "0" * 64, workspace)
    (old,) = list_workers()
    assert (old.workspace_path, old.workspace_name, old.node_id) == (None, "legacy-sloon", 12)
    (old_with_path,) = list_workers(known_workspaces=(workspace,))
    assert old_with_path.workspace_path == workspace.resolve()
    assert old_with_path.workspace_name == workspace.name
    assert not fmt(tmux, f"{SESSION}:={name}", "#{@sloon_worker_workspace}")


@pytest.mark.parametrize("exited, copies", [(False, 1), (False, 2), (True, 2)])
def test_kill_worker_closes_only_its_displays(tmux, monkeypatch, tmp_path, exited, copies):
    other, _, other_app = interface(tmux, monkeypatch, "other")
    targets = [interface(tmux, monkeypatch, f"target-{index}") for index in range(copies)]
    unrelated = tmp_path / "unrelated.sloon"
    foreign = tmp_path / "foreign.sloon"
    command = ("/bin/sh", "-c", "exit 7") if exited else SHELL
    tmux.execute(unrelated, 1, SHELL, tmp_path, source=other_app)
    other_view, other_pane = viewer(tmux, other)
    other_identity = worker(tmux, other_view)
    for window, _, pane in targets:
        tmux.execute(foreign, 1, command, tmp_path, source=pane)
        tmux_view, _ = viewer(tmux, window)
        target_window = worker(tmux, tmux_view).split()[0]
    if exited:
        eventually(lambda: tmux.dead(target_window))
    set_caller(tmux, other_app, monkeypatch)
    target = next(item for item in list_workers() if item.workspace_path == foreign.resolve())
    assert target.running != exited

    kill_worker(target)

    assert set(tmux.windows()) == {other_identity.split()[0]}
    assert viewer(tmux, other) == [other_view, other_pane]
    assert worker(tmux, other_view) == other_identity
    assert fmt(tmux, other, "#{pane_id}") == other_app
    for window, prior, app in targets:
        assert pane_ids(tmux, window) == [prior, app]
        assert fmt(tmux, window, "#{pane_id}") == app


def test_can_kill_legacy_worker_without_a_workspace_path(tmux, monkeypatch, tmp_path):
    outer, prior, app = interface(tmux, monkeypatch, "legacy-view")
    digest = hashlib.sha256(os.fsencode(tmp_path / "legacy.sloon")).hexdigest()
    tmux.run("new-session", "-d", "-s", SESSION, "-n", f"legacy-sloon-12-{digest}", *SHELL)
    tmux.run("set-option", "-w", "-t", f"={SESSION}:", "remain-on-exit", "on")
    set_caller(tmux, app, monkeypatch)
    (legacy,) = list_workers()
    assert legacy.workspace_path is None
    attach_worker(legacy)

    kill_worker(legacy)

    assert list_workers() == ()
    assert pane_ids(tmux, outer) == [prior, app]
    assert fmt(tmux, outer, "#{pane_id}") == app


def test_kill_worker_revalidates_its_pane_in_the_tmux_command_queue(tmux, monkeypatch, tmp_path):
    outer, _, app = interface(tmux, monkeypatch, "race")
    tmux.execute(tmp_path / "target.sloon", 1, SHELL, tmp_path, source=app)
    view, panel = viewer(tmux, outer)
    window, pane, pid, _ = worker(tmux, view).split()
    set_caller(tmux, app, monkeypatch)
    (entry,) = list_workers()
    run = _Tmux.run

    def replace_before_kill(self, *args, **kwargs):
        if args[-1] == "display-message -p sloon-worker-ownership-changed":
            tmux.run("respawn-pane", "-k", "-t", pane, "/bin/sleep", "300")
        return run(self, *args, **kwargs)

    monkeypatch.setattr(_Tmux, "run", replace_before_kill)
    with pytest.raises(RuntimeError, match="Cannot verify ownership"):
        kill_worker(entry)

    assert set(tmux.windows()) == {window}
    assert fmt(tmux, pane, "#{pane_dead}") == "0"
    assert fmt(tmux, pane, "#{pane_pid}") != pid
    assert viewer(tmux, outer) == [view, panel]
