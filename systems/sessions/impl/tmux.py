"""Launch and reopen command windows on the caller's tmux server."""

from collections.abc import Sequence
import hashlib
import os
from pathlib import Path
import re
import subprocess


_SESSION = "sloon-sessions"
_ESCAPES = str.maketrans({"\\": "\\\\", '"': '\\"', "$": "\\$", "\n": "\\n", "~": "\\~"})


def _quote(value: str) -> str:
    """Quote one argument for tmux's command parser."""
    return '"' + value.translate(_ESCAPES) + '"'


def execute(
    workspace_path: Path,
    node_id: int,
    command: Sequence[str],
    cwd: Path,
) -> None:
    tmux = os.environ.get("TMUX", "")
    pane = os.environ.get("TMUX_PANE", "")
    socket, *server = tmux.rsplit(",", 2)
    if not socket or len(server) != 2 or not re.fullmatch(r"%[0-9]+", pane):
        raise RuntimeError("Sessions requires a calling tmux pane")

    def run(*args: str) -> str:
        result = subprocess.run(
            ["tmux", "-N", "-S", socket, *args],
            capture_output=True, text=True, errors="surrogateescape",
        )
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or f"tmux {args[0]} failed")
        return result.stdout

    workspace = workspace_path.resolve()
    label = re.sub(r"[^\w-]", "-", workspace.name)[:40].strip("-") or "workspace"
    digest = hashlib.sha256(os.fsencode(workspace)).hexdigest()
    name = f"{label}-{node_id}-{digest}"
    target = f"={_SESSION}:={name}"

    origin = run("display-message", "-p", "-t", pane, "#{window_id}").strip()
    clients = []
    for line in run("list-clients", "-F", "#{client_name}\t#{window_id}").splitlines():
        client, _, window = line.rpartition("\t")
        if window == origin:
            clients.append(client)
    if len(clients) == 1:
        switch = f"switch-client -E -c {_quote(clients[0])} -t {target}"
    else:
        switch = "display-message -p client-error"

    session_exists = "#{S:#{?#{==:#{session_name}," + _SESSION + "},1,}}"
    window_exists = (
        "#{S:#{?#{==:#{session_name}," + _SESSION + "},"
        "#{W:#{?#{==:#{window_name}," + name + "},1,}},}}"
    )
    directory = cwd.absolute()
    if not directory.is_dir() or not os.access(directory, os.X_OK):
        create = "display-message -p cwd-error"
    elif not command or not command[0] or any("\0" in arg for arg in command):
        create = "display-message -p command-error"
    else:
        # Start with an empty pane so even an immediately exiting command
        # sees remain-on-exit enabled from its first instruction.
        initial = f"new-session -d -E -s {_SESSION} -n {name} \"\""
        next_window = f"new-window -d -t ={_SESSION}: -n {name} \"\""
        create = (
            f"if-shell -F {_quote(session_exists)} {_quote(next_window)} {_quote(initial)}"
            f" ; set-option -t ={_SESSION}: destroy-unattached off"
            f" ; set-option -w -t {target} remain-on-exit on"
            f" ; set-option -w -t {target} allow-rename off"
        )
        # Check cwd in the child too: tmux can fall back to a different
        # directory when its requested cwd disappears before launch.
        script = (
            'cd "$1" || exit; shift; '
            'case "$1" in -*) program=$(command -v -- "$1") || exit 127; shift; '
            'case "$program" in -*) program=./$program;; esac; '
            'set -- "$program" "$@";; esac; exec "$@"'
        )
        argv = ["/bin/sh", "-c", script, "sh", str(directory), *command]
        create += f" ; respawn-pane -k -t {target} " + " ".join(map(_quote, argv))

    # Both the lookup and its chosen branch run on the server's command
    # queue. A format-only conditional does not yield to another request.
    result = run("if-shell", "-F", window_exists, switch, create).strip()
    if result == "client-error":
        raise RuntimeError(f"Cannot identify the calling tmux client ({len(clients)} candidates)")
    if result == "cwd-error":
        raise NotADirectoryError(f"Cannot enter working directory: {directory}")
    if result == "command-error":
        raise ValueError("The command must contain a nonempty executable and no NUL characters")
