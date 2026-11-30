"""Public contract for independent interactive command sessions.

Sessions uses the caller's existing tmux server. It creates the shared
``sloon-sessions`` session on demand and uses one window per workspace and node.
The window name contains a readable workspace name, the node ID, and a
deterministic hash of the normalized absolute workspace path. A command and
its working directory play no part in window identity.

When a window is absent, create it and launch the supplied argv in the
specified working directory. Preserve argument boundaries and literal values.
Return after launch without waiting for completion or changing the caller's
active session or window. Concurrent requests for the same identity create
only one window.

When a window is present, switch the calling tmux client to it, including
when the pane is dead. Leave its command, input, and execution environment
untouched. It remains available after command exit with any status and after
the consumer exits. A later consumer finds it directly in tmux.

Users manage windows and the shared session through tmux. If either has
been removed, recreate it as needed. Sessions does not modify unrelated
sessions or windows and keeps no state outside tmux.

Report creation and switching errors to the caller. Operation outside tmux
is unsupported. Switching requires one identifiable client viewing the
calling pane's window. When multiple clients share that view, tmux cannot
attribute a pane process to a particular client. Report the absence of a
unique client as a switching error. Clients attached to the shared session
see that session's active window according to normal tmux behavior. A
command's failure after tmux starts the pane belongs to the pane, including
the exit status.

Sessions uses tmux, its host's POSIX shell, and the Python standard library.
Process status,
completion notifications, termination, cleanup, enumeration, logs,
scheduling, graph or AI behavior, and recovery after server termination or
machine restart are outside this contract.
"""

from collections.abc import Sequence
from pathlib import Path


def execute(
    workspace_path: Path,
    node_id: int,
    command: Sequence[str],
    cwd: Path,
) -> None:
    """Launch a command in a new window or switch to the existing window."""
    ...
