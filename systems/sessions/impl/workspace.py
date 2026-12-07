"""Create and recover the outer tmux workspace for the launcher."""

from collections.abc import Sequence
import hashlib
import os
import shlex

from .tmux import (
    _APPLICATION,
    _BOOTSTRAP,
    _Tmux,
    _await_bootstrap,
    _pane_command,
    _windows,
)


_APP = "sloon-app"
_WORKSPACE = "@sloon_workspace"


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
        "set-option", "-wF", "-t", target, _APPLICATION, "#{pane_id}",
    )


def _expected_command(tmux: _Tmux, pane: str, expected: Sequence[str]) -> bool:
    actual = _pane_command(tmux, pane)
    # Older launchers passed one shell command string.
    return actual == tuple(expected) or actual == (shlex.join(expected),)


def _start_pane(tmux: _Tmux, pane: str, command: Sequence[str]) -> None:
    if _pane_command(tmux, pane) == _BOOTSTRAP:
        _await_bootstrap(tmux, pane)
    elif not _expected_command(tmux, pane, command):
        raise RuntimeError("A workspace pane has been repurposed")
    if tmux.format(pane, "#{pane_dead}") == "1":
        # Without -k, tmux refuses to replace a live process, including
        # one that might have been started outside Sloon during repair.
        tmux.run("respawn-pane", "-t", pane, *command)
        tmux.run("select-pane", "-t", pane)


def _repair_application(tmux: _Tmux, window: str, command: Sequence[str]) -> None:
    pane = tmux.option(window, _APPLICATION)
    if not pane or tmux.pane_window(pane) != window:
        # Keep a surviving Session or unrelated pane in place. Record the
        # replacement in the same tmux queue as the split.
        pane = tmux.run(
            "split-window", "-fbh", "-l", "65%", "-t", window,
            "-P", "-F", "#{pane_id}", *_BOOTSTRAP, ";",
            "set-option", "-wF", "-t", window, _APPLICATION, "#{pane_id}",
        )
        if tmux.pane_window(pane) != window or tmux.option(window, _APPLICATION) != pane:
            raise RuntimeError("Could not verify the new application pane")
    _start_pane(tmux, pane, command)


def open_workspace(name: str, application: Sequence[str]) -> None:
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
            if owner and tmux.option(window, _APPLICATION):
                _repair_application(tmux, window, application)
        else:
            window = _prepare_window(tmux, key)
            _repair_application(tmux, window, application)
        if not existing:
            tmux.run("rename-window", "-t", window, name)
        if tmux.calling_client(origin, outer_only=True) != client:
            raise RuntimeError("The calling tmux client changed while opening the workspace")
        tmux.run("switch-client", "-E", "-c", client, "-t", f"={_APP}:{window}")
