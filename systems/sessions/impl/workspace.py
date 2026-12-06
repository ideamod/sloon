"""Create and recover the outer tmux workspace for the launcher."""

from collections.abc import Sequence
import hashlib
import os
import shlex

from .tmux import (
    _BOOTSTRAP,
    _CONTROL,
    _VIEW,
    _Tmux,
    _attached_pane,
    _await_bootstrap,
    _pane_command,
    _register,
    _sessions,
    _windows,
)


_APP = "sloon-app"
_WORKSPACE = "@sloon_workspace"
_VISUAL = "@sloon_visual_pane"
_READY = "@sloon_workspace_ready"


def _workspace_key(name: str) -> str:
    return hashlib.sha256(os.fsencode(name)).hexdigest()


def _prepare_window(tmux: _Tmux, key: str) -> str:
    # Use a reserved bootstrap name so an incomplete window is never
    # mistaken for a legacy workspace. Publish its real name after setup.
    name = f"sloon-workspace-{key}"
    target = f"={_APP}:={name}"
    if tmux.format(f"={_APP}:", "#{session_name}") == _APP:
        create = ("new-window", "-d", "-t", f"={_APP}:", "-n", name)
    else:
        create = ("new-session", "-d", "-E", "-s", _APP, "-n", name)
    return tmux.run(
        *create, "-P", "-F", "#{window_id}", *_BOOTSTRAP, ";",
        "set-option", "-t", f"={_APP}:", "destroy-unattached", "off", ";",
        "set-option", "-w", "-t", target, _WORKSPACE, key, ";",
        "set-option", "-w", "-t", target, "automatic-rename", "off", ";",
        "set-option", "-w", "-t", target, "remain-on-exit", "on", ";",
        "set-option", "-wF", "-t", target, _VISUAL, "#{pane_id}",
    )


def _expected_command(tmux: _Tmux, pane: str, expected: Sequence[str]) -> bool:
    actual = _pane_command(tmux, pane)
    # Older launchers passed one shell command string.
    return actual == tuple(expected) or actual == (shlex.join(expected),)


def _bootstrap_split(tmux: _Tmux, window: str, role: str, flags: str, target: str,
                     size: str) -> str:
    # The split makes its pane active. Record that role in the same tmux
    # command queue, even if the request process exits before reading stdout.
    pane = tmux.run(
        "split-window", flags, "-l", size, "-t", target, "-P", "-F", "#{pane_id}", *_BOOTSTRAP, ";",
        "set-option", "-p", "-t", window, "remain-on-exit", "on", ";",
        "set-option", "-wF", "-t", window, role, "#{pane_id}",
    )
    if tmux.pane_window(pane) != window or tmux.option(window, role) != pane:
        raise RuntimeError("Could not verify the new workspace pane")
    return pane


def _start_pane(tmux: _Tmux, pane: str, command: Sequence[str]) -> None:
    if _pane_command(tmux, pane) == _BOOTSTRAP:
        _await_bootstrap(tmux, pane)
    elif not _expected_command(tmux, pane, command):
        raise RuntimeError("A workspace pane has been repurposed")
    if tmux.format(pane, "#{pane_dead}") == "1":
        # Without -k, tmux refuses to replace a live process, including
        # one that might have been started outside Sloon during repair.
        tmux.run("respawn-pane", "-t", pane, *command)


def _repair_layout(tmux: _Tmux, window: str, visualize: Sequence[str],
                   control: Sequence[str]) -> None:
    left = tmux.option(window, _VISUAL)
    right = tmux.option(window, _CONTROL)
    live_left = bool(left and tmux.pane_window(left) == window)
    live_right = bool(right and tmux.pane_window(right) == window)
    if live_left and live_right and tmux.option(window, _READY):
        if all(tmux.format(pane, "#{pane_dead}") == "0" and _expected_command(tmux, pane, command)
               for pane, command in ((left, visualize), (right, control))):
            return

    if not live_left:
        panes = tmux.run("list-panes", "-t", window, "-F", "#{pane_id}").splitlines()
        visual = [pane for pane in panes if _expected_command(tmux, pane, visualize)]
        if len(visual) > 1:
            raise RuntimeError("Multiple panes claim the workspace Visualization")
        # A full-height split preserves a surviving Control and Session stack.
        left = visual[0] if visual else _bootstrap_split(tmux, window, _VISUAL, "-fbh", window, "65%")
        tmux.set_window(window, _VISUAL, left)
    if not live_right:
        screen = next((pane for view in _sessions(tmux) if view.marked and view.outer == window
                       if (pane := _attached_pane(tmux, view.id, window))), "")
        if screen:
            right = _bootstrap_split(tmux, window, _CONTROL, "-bv", screen, "36%")
        else:
            right = _bootstrap_split(tmux, window, _CONTROL, "-h", left, "35%")
    _register(tmux, right)
    _start_pane(tmux, left, visualize)
    _start_pane(tmux, right, control)
    tmux.run("select-pane", "-t", right)
    tmux.set_window(window, _READY, "1")


def open_workspace(name: str, visualize: Sequence[str], control: Sequence[str]) -> None:
    tmux = _Tmux()
    key = _workspace_key(name)
    with tmux.serialized():
        origin = tmux.pane_window(tmux.pane)
        if not origin:
            raise RuntimeError("Cannot find the calling tmux pane")
        client = tmux.calling_client(origin, outer_only=True)
        windows = _windows(tmux, f"={_APP}")
        existing = [window for window, title in windows if title == name]
        reservations = [window for window, title in windows if title == f"sloon-workspace-{key}"]
        if len(existing) + len(reservations) > 1:
            raise RuntimeError("Multiple tmux windows claim this Sloon workspace")
        if existing or reservations:
            window = (existing or reservations)[0]
            owner = tmux.option(window, _WORKSPACE)
            if owner and owner != key or reservations and owner != key:
                raise RuntimeError("Cannot verify ownership of the workspace reservation")
            if owner or tmux.option(window, _CONTROL):
                _repair_layout(tmux, window, visualize, control)
        else:
            window = _prepare_window(tmux, key)
            _repair_layout(tmux, window, visualize, control)
        if not existing:
            tmux.run("rename-window", "-t", window, name)
        if tmux.calling_client(origin, outer_only=True) != client:
            raise RuntimeError("The calling tmux client changed while opening the workspace")
        tmux.run("switch-client", "-E", "-c", client, "-t", f"={_APP}:{window}")
