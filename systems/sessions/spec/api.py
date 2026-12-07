"""Public contract for independent interactive command sessions.

Worker identity and lifetime
----------------------------
Sessions uses the caller's existing tmux server. It creates the shared
``sloon-sessions`` session on demand and uses one worker window per workspace
and node. The window name contains a readable workspace name, the node ID,
and a deterministic hash of the normalized absolute workspace path. Command
and working directory play no part in window identity.

When the worker window is absent, launch the supplied argv in the specified
working directory. Preserve argument boundaries and literal values. Validate
launch inputs when creating a worker. Concurrent requests for the same
identity create one worker. Return without waiting for the worker to exit.
When the window exists, reuse it even if the pane is dead. Leave its command,
input, and execution environment untouched. Fresh argv and cwd do not
reconfigure an existing worker.

A worker stays in its original window, with the pane and its exit status
retained after command exit with any status. Sessions does not move worker
panes. The owner session persists without attached clients. Workers remain
available after the consumer, a Session pane, or a managed interface closes.
A command failure after tmux starts the pane belongs to the worker pane.
Distinguish a worker that was launched from a window reserved during an
incomplete launch. Retry launch only when tmux confirms the pane never
started a command. Preserve an existing live or exited worker, including
workers created before launch metadata was introduced.

Global discovery and existing-worker attachment
------------------------------------------------
On the caller's tmux server, discover verified Sloon worker windows in
batches, including running and exited workers and workers with surviving
verified links after owner loss. Count each worker once regardless of
viewer links. Exclude an incomplete bootstrap, conflicting ownership,
viewer panes, interface panes, and unrelated resources. Discovery is
read-only and never repairs ownership or attaches a viewer. With no tmux
environment the inventory is empty.

Record the normalized absolute workspace path in tmux when creating a
worker or reusing an existing worker through normal execution. The path
does not participate in attachment and must match the existing identity
digest before it can be used. For workers with only a legacy hashed
identity, use a matching known workspace path when available. Otherwise
return the stored workspace label and node ID. Sessions never reads the
workspace database.

Selecting an inventory entry revalidates the server and exact worker
window, pane and launch identity. A worker that exits in the meantime is
still attachable if its retained pane is the same. A missing, replaced,
or unverifiable worker raises an error. For an existing worker, recover
the verified owner as necessary and use the registered interface's
normal Session presentation. This path never launches or restarts a
worker or evaluates a node. It preserves outer pane focus.

Managed interfaces
------------------
The tmux workspace launcher registers its single application pane. A
directly opened application can also register its pane. An execution is
managed only when the caller's actual pane is registered in its original
outer window on the same server. A session or window name, pane placement, or the presence of
``TMUX`` alone is insufficient. A nested client and the programs it
displays are outside that registered application pane.

On the first successful interactive execution in a managed interface,
create a detached full-height horizontal split on the right of the window.
The unified application remains in its existing pane. A registered legacy
Control pane retains its existing split behavior.
The first request displays its worker whether created or already present.
Later requests reuse the live Session pane and its viewer to display the
requested window. A fresh request recreates a missing pane or viewer.

Each outer window with a Session pane has one nested tmux client attached
to its own temporary session grouped with ``sloon-sessions``. The group
shares worker windows, while each viewer has an independent current
window. Select the worker window within that temporary session. Creating
or switching the Session pane preserves the outer client's session,
window, and active pane. Keyboard focus stays in the application when the user
executes a node there. Selection in the owner and other viewers stays
independent. Clients sharing one outer window share its display and
follow native tmux pane focus rules. Separate outer windows can view and
interact with the same worker using native tmux input and sizing behavior.
Attaching a viewer must not import its environment into the worker owner.
The Session pane provides a live terminal for arbitrary interactive
applications.

Keyboard and pane closure
-------------------------
Provide a documented outer navigation and Session close path that works
while an application is reading input. Closing the active Session pane
through this path returns focus to the application in a standard workspace. Closing an
inactive Session pane preserves the active pane. Raw tmux pane closure
follows native focus behavior.

Use outer tmux's native navigation to focus the Session pane manually.
Use native pane targeting and ``send-prefix``.
Disable prefix handling in the nested viewer and use a separate empty
key table so outer bindings apply once. Preserve existing global bindings.
Embedded presentation requires tmux's ``destroy-unattached keep-last``
option, introduced in tmux 3.4. Compatibility was verified on tmux 3.7b.
Older versions remain unverified. If viewer setup is unsupported, report
the presentation failure without switching the outer client away from
its workspace.

Viewer lifetime and errors
--------------------------
Closing the Session pane removes its nested client. Closing the workspace
window also removes its nested client. Detaching an outer client leaves
its workspace window and viewer intact while the window exists. A newly
created workspace starts with one application pane, including when a
previous interface for the workspace was closed.

Destroy the temporary viewer session when its last client disappears.
Use tmux's grouped-session lifetime behavior and keep the owner and
workers intact. Arm automatic cleanup after the nested client attaches.
Explicit cleanup targets only the registered viewer session or pane.
Revalidate current resource ownership before cleanup. A reused pane ID
alone does not authorize terminating a process. Identify an attached
viewer by its session, terminal and process, and preserve a replacement
process in a repurposed pane. Exclude the owner and other viewers. If the
owner was removed outside Sloon and only the viewer's links keep workers
alive, preserve those links. On a later request, restore the owner from
a verified surviving Sloon group, including after a viewer is renamed. Restore ownership
before reusing a worker or cleaning up its last surviving link. If an
existing matching worker may belong to a conflicting group, report the
conflict before launching another worker.

Users may remove worker windows through tmux. Closing an original worker
window removes it across the group. Viewers follow tmux's fallback
selection, or disappear when their group has no windows. The next explicit
execution for the removed identity creates a new worker. Worker exit or
window deletion never triggers an automatic launch.

Explicit worker termination
---------------------------
Terminate and remove the worker for the normalized workspace path and node
ID, whether its command is running or has exited. A missing worker is a
no-op, including on repeated requests, and creates no tmux resources.
If the caller supplies a delegated node ID, check it only when the
requested node has no worker. Keep both lookups under the same lock.
Use the same server validation, serialization, discovery, and owner
recovery as execution. Report ambiguous ownership and preserve unverifiable
resources. Close the verified embedded Session panes displaying the worker
in every managed interface. Preserve unrelated workers, viewers, windows,
panes, and workspaces, and leave keyboard focus in the application when invoked
there. The next execution for that identity launches a fresh worker.

An inventory entry can also target termination directly. Revalidate its
server, worker window, pane, process, and launch identity under the same
lock. Use the same ownership checks, owner recovery, and viewer cleanup as
node-targeted termination. Resolve no node or workspace metadata and
follow no delegation. A stale, missing, or replaced worker raises an
error and cannot authorize terminating a replacement. A worker that has
exited in place remains eligible.

Report launch and presentation errors to the caller. A failed presentation
leaves any successfully launched worker available for retry. Clean up
incomplete viewer creation and preserve the previous display and focus
when still available. Concurrent or repeated requests for one interface
must leave at most one live viewer and one Session pane. Keep registration
and live viewer identity in tmux, validate stable pane, window, and session
IDs before acting, and treat stale viewer state as recoverable. Record a
viewer reservation at creation. Reconcile a verified reservation even
when the consumer exits before publishing the viewer in its outer window.
Adopt a verified attached viewer or remove a verified unused reservation
while its worker links are still protected. Incomplete viewer state in
one interface does not prevent unrelated requests.

Validate the server PID from ``TMUX`` against the server reached through its
socket before using pane or window IDs. Use bounded tmux subprocess calls
and bounded serialization scoped to the canonical socket. Separate
sockets in one directory must make independent progress. Sessions keeps
no state in a workspace database or external registry. Leave unrelated
tmux sessions and windows untouched.

Unmanaged execution
-------------------
Outside a registered application or legacy Control pane, creating a worker returns without
changing the caller's active session or window. If the worker already
exists, switch the calling tmux client to the worker in ``sloon-sessions``,
including when the pane is dead. A switch requires exactly one identifiable
client viewing the calling pane's window. Report zero or multiple candidates
as a switching error. Clients attached to the owner session see its active
window according to normal tmux behavior. Operation outside tmux is
unsupported. Unmanaged execution does not create an embedded viewer.

Sessions uses tmux, its host's POSIX shell, and the Python standard
library. Completion notifications, scheduling, and recovery
after server termination or machine restart are outside the contract.
"""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path


def register_interface(application_pane: str) -> None:
    """Register a managed interface from the tmux workspace launcher.

    Resolve the exact application pane ID on the caller's tmux server
    and record its outer window and application pane identity in tmux.
    Registration is idempotent for the same pane and window. A replacement
    can be registered after the previous pane is gone from that window. Report an invalid or
    conflicting registration without creating a worker, viewer, or pane.
    The outer window owns the registration lifetime.
    """
    ...


def application_interface() -> AbstractContextManager[None]:
    """Register a directly opened application for the duration of its run.

    Outside tmux this has no effect. Preserve an existing launcher-owned
    registration. On exit remove only a registration made by this context.
    """
    ...


def open_workspace(name: str, application: Sequence[str]) -> None:
    """Open or recover a tmux workspace for the uniquely identified outer client.

    This launcher entry point shares Sessions' socket validation and
    serialization. Identify the caller by its exact pane and outer client.
    Report absent or ambiguous clients and exclude nested viewers as
    switching targets. Serialize lookup, creation, and registration by
    workspace window name. Record initialization progress in tmux.

    Reuse a ready workspace and preserve its layout and viewer. Complete
    interrupted setup or restore a missing or exited application pane using
    verified layout metadata. Reuse an existing legacy workspace window
    without replacing its panes. A new window for the same workspace uses
    the unified application and can reattach the existing workers. Preserve unrelated panes, live processes,
    and worker windows during repair. Leave an ambiguous workspace intact
    and report the conflict. Switch only the validated outer client.
    """
    ...


@dataclass(frozen=True)
class Worker:
    """An inventory entry with tested presentation state and an attachment token."""

    workspace_path: Path | None
    workspace_name: str
    node_id: int
    running: bool
    _server_socket: Path = field(repr=False)
    _server_pid: str = field(repr=False)
    _identity: str = field(repr=False)
    _attempt: str = field(repr=False)
    _window_id: str = field(repr=False)
    _pane_id: str = field(repr=False)
    _pane_pid: str = field(repr=False)


def list_workers(*, known_workspaces: Sequence[Path] = ()) -> tuple[Worker, ...]:
    """Return a read-only inventory usable on the caller's tmux server."""
    ...


def attach_worker(worker: Worker) -> None:
    """Present the exact existing worker in the registered calling interface."""
    ...


def kill_worker(worker: Worker) -> None:
    """Terminate the exact worker identified by an inventory entry."""
    ...


def execute(
    workspace_path: Path,
    node_id: int,
    command: Sequence[str],
    cwd: Path,
) -> None:
    """Launch or reuse a worker and present it according to the caller's pane."""
    ...


def kill(
    workspace_path: Path,
    node_id: int,
    *,
    delegated_node_id: int | None = None,
) -> None:
    """Terminate a running or exited worker and close its embedded displays."""
    ...


"""Required Sessions contract and integration tests.

Retain the unmanaged contract suite, including literal argv and cwd,
immediate exits, normalized identity, concurrent first launch, removal and
recreation, and client-attribution errors. Add tests on a private tmux
socket with real clients and PTYs for these managed behaviors.

- Register an existing application pane without creating a worker or viewer.
  Reject invalid or conflicting registrations. An unregistered window
  with a familiar name and the other panes of a registered window
  use unmanaged execution. Verify the same behavior outside tmux as before.
- First execute with a new worker and with a worker created from an
  unmanaged caller. Assert the right-side split, the Session pane's full
  height, the nested client attached to the grouped viewer, the displayed
  worker, and focus remaining in the application. Assert that the outer client
  stays on its window. Test multiple clients viewing the same registered
  window.
- Switch between two workers and back through the same viewer. Verify
  unchanged worker window ID, pane ID, PID, and PTY, and preserved shell
  state, scrollback, and unsaved state in a full-screen terminal application.
  Verify that switching from the application leaves focus there. Manually focus
  Session using outer tmux navigation, send interactive input through an
  attached outer client, and verify terminal resize reaches the worker.
- Use two managed windows on one server. Verify independent viewer
  selection and unchanged owner selection when choosing existing windows.
  Open the same worker from both and verify both can interact with its
  single PTY under tmux's configured sizing policy.
- Verify repeated and concurrent requests for one interface and concurrent
  first launch of one worker from separate interfaces. Inject viewer
  creation, attach, or window selection failure. Confirm a worker survives
  the error, incomplete viewer artifacts are removed, an existing usable
  display is preserved, and a later request succeeds.
- Close the Session pane and verify that the application pane remains, worker survival,
  and viewer cleanup. Recreate it by executing the same node again. Close
  the outer window with a live worker displayed, detach and reattach an
  intact interface, and create a fresh interface. Verify worker identity,
  independent viewer lifetimes, and cleanup when the final viewer leaves.
- Exercise outer navigation, literal forwarding of reserved keys, and
  the supported Session close action while an interactive application
  has focus. Verify focus after closing an active and an inactive pane.
- Exit a worker and reopen the dead pane with its exit status. Delete the
  original window while viewed, including deletion of the last worker.
  Verify native fallback or viewer teardown and a fresh launch only after
  execution. Remove the owner while linked workers survive and verify
  ownership can be restored without duplicate launches or lost workers.
- Verify registration, viewer setup and cleanup, and keyboard setup leave
  unrelated sessions, windows, clients, and existing global tmux options
  and bindings alone. Exercise a non-default prefix and lifecycle options.
- Interrupt initialization after reserving a viewer, before creating its
  pane, and before publishing the attached viewer. Retry on the same and
  other interfaces and from a standalone caller. Verify reservation and
  client cleanup and preservation of workers. Repurpose a former viewer
  pane before retrying and verify its replacement process survives.
- Interrupt a worker launch before the command starts and verify a single
  successful retry. Exercise owner recovery through a renamed viewer
  without duplicating a live worker.
- Reject a stale server identity even if a replacement server at the
  same socket has reused a pane ID. Inject a slow tmux request and verify
  bounded failure and independent progress on another socket in the same
  directory.
- Kill running, exited, and missing workers, including repeated calls.
  Close all embedded displays of the targeted worker, preserve unrelated
  resources, and verify that the next execution creates a fresh worker.
  Exercise concurrent kill and execute requests, surviving owner links,
  and ownership conflicts on isolated tmux servers.
"""
