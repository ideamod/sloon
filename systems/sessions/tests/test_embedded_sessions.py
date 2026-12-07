from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import os
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
from threading import Barrier

import pytest

from systems.sessions import register_interface
from systems.sessions.impl.tmux import _Tmux
from systems.sessions.tests.test_sessions_contract import SESSION, eventually, tmux


SHELL = ("/bin/sh", "-i")


def fmt(server, target, pattern):
    return server.run("display-message", "-p", "-t", target, pattern)


def interface(server, monkeypatch, name):
    server.new_session(name)
    window = fmt(server, f"{name}:", "#{window_id}")
    visual = fmt(server, window, "#{pane_id}")
    control = server.run("split-window", "-dh", "-t", visual, "-P", "-F", "#{pane_id}", "/bin/sh")
    with monkeypatch.context() as environment:
        for key in ("TMUX", "TMUX_PANE"):
            environment.setenv(key, server.consumer_env(control)[key])
        register_interface(control)
        register_interface(control)
        with pytest.raises(RuntimeError, match="registered"):
            register_interface(visual)
        with pytest.raises(RuntimeError, match="missing"):
            register_interface("%999999")
    server.run("select-pane", "-t", control)
    return window, visual, control


def pane_ids(server, window):
    return server.run("list-panes", "-t", window, "-F", "#{pane_id}").splitlines()


def viewer(server, window):
    return fmt(server, window, "#{@sloon_view}").split()


def sessions(server):
    return server.run("list-sessions", "-F", "#{session_id}").splitlines()


def worker(server, session):
    return fmt(server, f"{session}:", "#{window_id} #{pane_id} #{pane_pid} #{pane_tty}")


def capture(server, pane, text):
    output = ""

    def contains_text():
        nonlocal output
        output = server.run("capture-pane", "-p", "-S", "-", "-t", pane)
        return output if text in output else None

    try:
        return eventually(contains_text)
    except pytest.fail.Exception:
        pytest.fail(f"{text!r} missing in {pane}: {output!r}")


def input_keys(handle, keys):
    _, fd = handle
    os.write(fd, keys)
    while select.select([fd], [], [], 0.02)[0]:
        os.read(fd, 65536)


@pytest.mark.parametrize("remove_owner", [False, True])
def test_kill_closes_all_displays_of_worker_and_preserves_others(
    tmux, monkeypatch, tmp_path, remove_owner,
):
    first, first_visual, first_control = interface(tmux, monkeypatch, "first")
    second, second_visual, second_control = interface(tmux, monkeypatch, "second")
    third, _, third_control = interface(tmux, monkeypatch, "third")
    client = tmux.attach("first")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=first_control)
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=second_control)
    different_workspace = tmp_path / "different.sloon"
    tmux.execute(different_workspace, 1, SHELL, tmp_path, source=third_control)
    target_view, _ = viewer(tmux, first)
    target_worker = worker(tmux, target_view)
    other_view, other_pane = viewer(tmux, third)
    other_worker = worker(tmux, other_view)
    if remove_owner:
        tmux.run("rename-session", "-t", target_view, "renamed-viewer")
        tmux.run("kill-session", "-t", f"={SESSION}")
        tmux.kill(tmp_path, 99, source=first_control)
        assert SESSION not in tmux.run("list-sessions", "-F", "#{session_name}").splitlines()

    tmux.kill(tmp_path, 1, source=first_control)

    assert set(pane_ids(tmux, first)) == {first_visual, first_control}
    assert set(pane_ids(tmux, second)) == {second_visual, second_control}
    assert fmt(tmux, first, "#{pane_id}") == first_control
    assert fmt(tmux, second, "#{pane_id}") == second_control
    assert tmux.client_location(client) == "first:home"
    assert viewer(tmux, third) == [other_view, other_pane]
    assert other_pane in pane_ids(tmux, third)
    assert worker(tmux, other_view) == other_worker
    assert set(tmux.windows()) == {other_worker.split()[0]}

    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=first_control)
    fresh_view, _ = viewer(tmux, first)
    assert worker(tmux, fresh_view).split()[0] != target_worker.split()[0]


def test_kill_of_last_worker_closes_embedded_pane(tmux, monkeypatch, tmp_path):
    window, visual, control = interface(tmux, monkeypatch, "managed")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    tmux.kill(tmp_path, 1, source=control)
    assert set(pane_ids(tmux, window)) == {visual, control}
    assert fmt(tmux, window, "#{pane_id}") == control


def test_kill_preserves_repurposed_embedded_pane(tmux, monkeypatch, tmp_path):
    window, _, control = interface(tmux, monkeypatch, "managed")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    _, pane = viewer(tmux, window)
    tmux.run("respawn-pane", "-k", "-t", pane, "/bin/sleep", "60")
    process = fmt(tmux, pane, "#{pane_pid}")
    tmux.kill(tmp_path, 1, source=control)
    assert pane in pane_ids(tmux, window)
    assert fmt(tmux, pane, "#{pane_pid} #{pane_dead}") == f"{process} 0"


def test_lazily_views_legacy_worker_and_repeated_closure(tmux, monkeypatch, tmp_path):
    origin = tmux.attach("origin")
    workspace = tmp_path.resolve()
    digest = hashlib.sha256(os.fsencode(workspace)).hexdigest()
    legacy_name = f"{workspace.name[:40].strip('-')}-1-{digest}"
    tmux.run("new-session", "-d", "-s", SESSION, "-n", legacy_name, *SHELL)
    tmux.run("set-option", "-w", "-t", f"={SESSION}:", "remain-on-exit", "on")
    identity = worker(tmux, SESSION)
    assert tmux.client_location(origin) == "origin:home"
    window, visual, control = interface(tmux, monkeypatch, "sloon-app")
    outer = tmux.attach("sloon-app")
    tmux.attach("sloon-app")
    original_size = fmt(tmux, visual, "#{pane_height}")
    assert pane_ids(tmux, window) == [visual, control]
    assert not viewer(tmux, window)

    for _ in range(3):
        tmux.execute(tmp_path, 1, ["/bin/false"], tmp_path / "missing", source=control)
        session, pane = viewer(tmux, window)
        assert sorted(pane_ids(tmux, window)) == sorted([visual, control, pane])
        assert fmt(tmux, visual, "#{pane_height}") == original_size
        assert int(fmt(tmux, pane, "#{pane_left}")) > int(fmt(tmux, control, "#{pane_left}"))
        assert fmt(tmux, pane, "#{pane_height}") == fmt(tmux, window, "#{window_height}")
        assert fmt(tmux, window, "#{pane_id}") == control
        assert fmt(tmux, f"{session}:", "#{session_group}") == SESSION
        assert tmux.client_location(outer) == "sloon-app:home"
        assert worker(tmux, session) == identity == worker(tmux, SESSION)
        tmux.run("kill-pane", "-t", pane)
        eventually(lambda: session not in sessions(tmux))
        assert pane_ids(tmux, window) == [visual, control]
        assert worker(tmux, SESSION) == identity
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    session, _ = viewer(tmux, window)
    tmux.run("kill-window", "-t", window)
    eventually(lambda: session not in sessions(tmux))
    assert worker(tmux, SESSION) == identity


def test_only_registered_control_uses_embedding(tmux, monkeypatch, tmp_path):
    _, visual, control = interface(tmux, monkeypatch, "sloon-app")
    outer = tmux.attach("sloon-app")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=visual)
    assert tmux.client_location(outer) == "sloon-app:home"
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=visual)
    assert tmux.client_location(outer).startswith(f"{SESSION}:")
    tmux.new_session("lookalike")
    lookalike = tmux.attach("lookalike")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source="lookalike")
    assert tmux.client_location(lookalike).startswith(f"{SESSION}:")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    assert len(viewer(tmux, fmt(tmux, control, "#{window_id}"))) == 2


def test_two_viewers_share_workers_and_keep_selection_independent(tmux, monkeypatch, tmp_path):
    first, _, first_control = interface(tmux, monkeypatch, "first")
    tmux.attach("first")
    first_terminal = tmux.clients[-1]
    second, _, second_control = interface(tmux, monkeypatch, "second")
    tmux.attach("second")
    second_terminal = tmux.clients[-1]
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=first_control)
    first_view, outer_pane = viewer(tmux, first)
    shell = worker(tmux, first_view)
    shell_pane = shell.split()[1]
    assert fmt(tmux, first, "#{pane_id}") == first_control
    tmux.run("select-pane", "-t", outer_pane)
    input_keys(first_terminal, b"export KEPT=original; cd /; echo SHELL-READY; "
               b'i=0; while [ "$i" -lt 100 ]; do echo scroll; i=$((i+1)); done\r')
    capture(tmux, shell_pane, "\nSHELL-READY\n")

    tmux.execute(tmp_path, 2, SHELL, tmp_path, source=second_control)
    second_view, second_pane = viewer(tmux, second)
    other = worker(tmux, second_view)
    assert fmt(tmux, second, "#{pane_id}") == second_control
    assert other != shell
    assert worker(tmux, first_view) == worker(tmux, SESSION) == shell
    tmux.run("select-pane", "-t", first_control)
    tmux.execute(tmp_path, 2, SHELL, tmp_path, source=first_control)
    assert viewer(tmux, first) == [first_view, outer_pane]
    assert worker(tmux, first_view) == worker(tmux, second_view) == other
    assert fmt(tmux, first, "#{pane_id}") == first_control
    tmux.run("select-pane", "-t", outer_pane)
    tmux.run("select-pane", "-t", second_pane)
    input_keys(first_terminal, b"echo FROM-FIRST\r")
    input_keys(second_terminal, b"echo FROM-SECOND\r")
    capture(tmux, other.split()[1], "\nFROM-FIRST\n")
    capture(tmux, other.split()[1], "\nFROM-SECOND\n")

    tmux.run("select-pane", "-t", first_control)
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=first_control)
    assert worker(tmux, first_view) == shell
    assert worker(tmux, second_view) == other
    assert fmt(tmux, first, "#{pane_id}") == first_control
    tmux.run("select-pane", "-t", outer_pane)
    input_keys(first_terminal, b'printf "%s:%s\\n" "$KEPT" "$PWD"\r')
    capture(tmux, shell_pane, "\noriginal:/\n")
    capture(tmux, shell_pane, "\nSHELL-READY\n")
    client, fd = first_terminal
    before = fmt(tmux, outer_pane, "#{pane_height} #{pane_width}")
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 32, 96, 0, 0))
    client.send_signal(signal.SIGWINCH)
    def resized():
        size = fmt(tmux, outer_pane, "#{pane_height} #{pane_width}")
        return size if size != before else None

    dims = eventually(resized)
    input_keys(first_terminal, b"sleep 0.4; stty size\r")
    capture(tmux, shell_pane, f"\n{dims}\n")


def test_concurrent_requests_for_same_worker_and_interface(tmux, monkeypatch, tmp_path):
    first, _, control1 = interface(tmux, monkeypatch, "first")
    second, _, control2 = interface(tmux, monkeypatch, "second")
    callers = (control1, control2, control1, control2, control1)
    barrier = Barrier(len(callers))
    command = [sys.executable, "-c", "with open('launches', 'a') as f: f.write('once\\n')"]

    def request(control):
        barrier.wait(timeout=5)
        tmux.execute(tmp_path, 1, command, tmp_path, source=control)

    with ThreadPoolExecutor(max_workers=len(callers)) as pool:
        list(pool.map(request, callers))
    key = worker(tmux, SESSION)
    eventually(lambda: tmux.dead(key.split()[0]))
    assert (tmp_path / "launches").read_text() == "once\n"
    assert len(tmux.windows()) == 1
    assert worker(tmux, viewer(tmux, first)[0]) == worker(tmux, viewer(tmux, second)[0]) == key
    assert len(pane_ids(tmux, first)) == len(pane_ids(tmux, second)) == 3


def test_native_keyboard_navigation_prefix_and_closure(tmux, monkeypatch, tmp_path):
    window, visual, control = interface(tmux, monkeypatch, "workspace")
    tmux.run("set-option", "-t", "workspace:", "prefix", "C-a")
    tmux.run("set-option", "-t", "workspace:", "prefix2", "C-g")
    tmux.run("set-option", "-t", "workspace:", "destroy-unattached", "off")
    tmux.run("set-option", "-t", "origin:", "destroy-unattached", "off")
    tmux.run("set-option", "-g", "destroy-unattached", "on")
    tmux.run("set-option", "-gw", "remain-on-exit", "on")
    global_options = tmux.run("show-options", "-g")
    bindings = tmux.run("list-keys")
    unrelated = tmux.attach("origin")
    tmux.attach("workspace")
    terminal = tmux.clients[-1]
    command = [
        sys.executable, "-c",
        "import os, tty; tty.setraw(0); print('READY', flush=True); "
        "open('keys', 'wb').write(os.read(0, 1) + os.read(0, 1)); "
        "os.read(0, 1)",
    ]
    tmux.execute(tmp_path, 1, command, tmp_path, source=control)
    session, pane = viewer(tmux, window)
    identity = worker(tmux, session)
    capture(tmux, identity.split()[1], "READY")
    assert fmt(tmux, window, "#{pane_id}") == control
    input_keys(terminal, b"\x01\x1b[C")
    eventually(lambda: fmt(tmux, window, "#{pane_id}") == pane)
    # Commands entered at the outer prompt have the same target pane.
    tmux.run("send-prefix", "-t", pane)
    tmux.run("send-prefix", "-2", "-t", pane)
    eventually(lambda: (tmp_path / "keys").exists() and (tmp_path / "keys").read_bytes() == b"\x01\x07")

    input_keys(terminal, b"\x01\x1b[D")
    eventually(lambda: fmt(tmux, window, "#{pane_id}") == control)
    input_keys(terminal, b"\x01:")
    input_keys(terminal, b"kill-pane -t '{right-of}'\r")
    eventually(lambda: session not in sessions(tmux))
    assert pane_ids(tmux, window) == [visual, control]
    assert fmt(tmux, window, "#{pane_id}") == control

    tmux.execute(tmp_path, 1, command, tmp_path, source=control)
    session, pane = viewer(tmux, window)
    input_keys(terminal, b"\x01\x1b[D")
    eventually(lambda: fmt(tmux, window, "#{pane_id}") == visual)
    input_keys(terminal, b"\x01:")
    input_keys(terminal, f"kill-pane -t {pane}\r".encode())
    eventually(lambda: session not in sessions(tmux))
    assert fmt(tmux, window, "#{pane_id}") == visual
    assert worker(tmux, SESSION) == identity
    assert tmux.client_location(unrelated) == "origin:home"
    assert tmux.run("show-options", "-g") == global_options
    assert tmux.run("list-keys") == bindings


def test_window_exit_and_recovery_of_surviving_owner_links(tmux, monkeypatch, tmp_path):
    window, visual, control = interface(tmux, monkeypatch, "workspace")
    tmux.execute(tmp_path, 1, ("/bin/sh", "-c", "exit 23"), tmp_path, source=control)
    session, panel = viewer(tmux, window)
    dead = worker(tmux, SESSION)
    eventually(lambda: fmt(tmux, dead.split()[1], "#{pane_dead_status}") == "23")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    assert worker(tmux, session) == dead
    tmux.execute(tmp_path, 2, SHELL, tmp_path, source=control)
    live = worker(tmux, session)
    tmux.run("kill-window", "-t", live.split()[0])
    assert worker(tmux, session) == dead
    tmux.run("kill-session", "-t", f"={SESSION}")
    tmux.run("kill-pane", "-t", panel)
    eventually(lambda: session in sessions(tmux))
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    restored, panel = viewer(tmux, window)
    assert restored != session
    assert worker(tmux, restored) == dead
    eventually(lambda: session not in sessions(tmux))

    tmux.run("kill-window", "-t", dead.split()[0])
    eventually(lambda: restored not in sessions(tmux))
    eventually(lambda: pane_ids(tmux, window) == [visual, control])
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    recreated, _ = viewer(tmux, window)
    assert worker(tmux, recreated) != dead


@pytest.mark.parametrize("failure", ["split-window", "select-window", "attach-session"])
def test_failed_viewer_setup_keeps_worker_retryable(tmux, monkeypatch, tmp_path, failure):
    from systems.sessions import execute

    window, visual, control = interface(tmux, monkeypatch, "workspace")
    env = tmux.consumer_env(control)
    monkeypatch.setenv("TMUX", env["TMUX"])
    monkeypatch.setenv("TMUX_PANE", env["TMUX_PANE"])
    run = _Tmux.run

    def fail_command(self, *args, **kwargs):
        if failure == "attach-session" and args[0] == "split-window":
            return run(self, *args[:9], "/usr/bin/false", **kwargs)
        if args[0] == failure:
            raise RuntimeError(f"injected {failure}")
        return run(self, *args, **kwargs)

    with monkeypatch.context() as injection:
        injection.setattr(_Tmux, "run", fail_command)
        with pytest.raises(RuntimeError, match=f"injected {failure}|nested tmux client|find pane|no such pane"):
            execute(tmp_path, 1, SHELL, tmp_path)
    identity = worker(tmux, SESSION)
    assert pane_ids(tmux, window) == [visual, control]
    assert set(tmux.run("list-sessions", "-F", "#{session_name}").splitlines()) == {
        "origin", "workspace", SESSION,
    }
    execute(tmp_path, 1, SHELL, tmp_path)
    assert worker(tmux, viewer(tmux, window)[0]) == identity


def test_failed_window_selection_preserves_previous_display(tmux, monkeypatch, tmp_path):
    from systems.sessions import execute

    window, _, control = interface(tmux, monkeypatch, "workspace")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    session, _ = viewer(tmux, window)
    identity = worker(tmux, session)
    env = tmux.consumer_env(control)
    monkeypatch.setenv("TMUX", env["TMUX"])
    monkeypatch.setenv("TMUX_PANE", env["TMUX_PANE"])
    run = _Tmux.run

    def fail_select(self, *args, **kwargs):
        if args[0] == "select-window":
            raise RuntimeError("injected window selection failure")
        return run(self, *args, **kwargs)

    with monkeypatch.context() as injection:
        injection.setattr(_Tmux, "run", fail_select)
        with pytest.raises(RuntimeError, match="injected window selection failure"):
            execute(tmp_path, 2, SHELL, tmp_path)
    assert fmt(tmux, window, "#{pane_id}") == control
    assert worker(tmux, session) == identity
    assert len(tmux.windows()) == 2
    execute(tmp_path, 2, SHELL, tmp_path)
    assert fmt(tmux, window, "#{pane_id}") == control
    assert worker(tmux, session) != identity


def test_full_screen_editor_keeps_unsaved_state(tmux, monkeypatch, tmp_path):
    editor = shutil.which("vim")
    if not editor:
        pytest.skip("vim is required for the full-screen terminal test")
    scratch = tmp_path / "scratch.txt"
    scratch.write_text("original buffer\n")
    window, _, control = interface(tmux, monkeypatch, "workspace")
    tmux.attach("workspace")
    terminal = tmux.clients[-1]
    command = (editor, "-u", "NONE", "-i", "NONE", "-n", scratch.name)
    tmux.execute(tmp_path, 1, command, tmp_path, source=control)
    session, screen = viewer(tmux, window)
    identity = worker(tmux, session)
    capture(tmux, screen, "original buffer")
    tmux.run("select-pane", "-t", screen)
    input_keys(terminal, b"Gounsaved text")
    capture(tmux, screen, "unsaved text")
    tmux.run("select-pane", "-t", control)
    tmux.execute(tmp_path, 2, SHELL, tmp_path, source=control)
    tmux.execute(tmp_path, 1, command, tmp_path, source=control)
    assert worker(tmux, session) == identity
    capture(tmux, screen, "unsaved text")
    assert scratch.read_text() == "original buffer\n"


def test_detach_reattach_and_open_fresh_workspace(tmux, monkeypatch, tmp_path):
    window, _, control = interface(tmux, monkeypatch, "workspace")
    outer = tmux.attach("workspace")
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    session, screen = viewer(tmux, window)
    identity = worker(tmux, session)
    tmux.run("select-pane", "-t", screen)
    tmux.run("detach-client", "-t", outer)
    eventually(lambda: tmux.client_location(outer) is None)
    assert viewer(tmux, window) == [session, screen]
    tmux.attach("workspace")
    assert fmt(tmux, window, "#{pane_id}") == screen

    tmux.run("kill-window", "-t", window)
    eventually(lambda: session not in sessions(tmux))
    assert worker(tmux, SESSION) == identity
    fresh, visual, control = interface(tmux, monkeypatch, "workspace")
    assert fresh != window and pane_ids(tmux, fresh) == [visual, control]
    assert not viewer(tmux, fresh)
    tmux.execute(tmp_path, 1, SHELL, tmp_path, source=control)
    assert worker(tmux, viewer(tmux, fresh)[0]) == identity
