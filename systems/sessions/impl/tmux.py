"""Launch workers and display them on the caller's tmux server."""

from collections.abc import Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import time
import uuid

from ..spec.api import Worker


_SESSION = "sloon-sessions"
_APPLICATION = "@sloon_application_pane"
_CONTROL = "@sloon_control_pane"
_VIEW = "@sloon_view"
_VIEW_WINDOW = "@sloon_view_window"
_VIEW_GROUP = "@sloon_view_group"
_RESERVATION = "SLOON_VIEW_RESERVATION"
_PENDING = "@sloon_worker_pending"
_ATTEMPT = "@sloon_worker_attempt"
_IDENTITY = "@sloon_worker_identity"
_WORKSPACE_PATH = "@sloon_worker_workspace"
_WORKER_ID = re.compile(r"([\w-]{1,40})-([1-9][0-9]*)-([0-9a-f]{64})")
_BOOTSTRAP = ("/bin/sh", "-c", "exit 125")
_COMMAND_TIMEOUT = 5
_LOCK_TIMEOUT = 10
_ATTACH_TIMEOUT = 3
_STALE = "sloon-stale-tmux-server"
_ESCAPES = str.maketrans({"\\": "\\\\", '"': '\\"', "$": "\\$", "\n": "\\n", "~": "\\~"})
_READ_COMMANDS = {"display-message", "list-clients", "list-panes", "list-sessions",
                  "list-windows", "show-options", "wait-for"}


def _quote(value: str) -> str:
    """Quote one argument for tmux's command parser."""
    return '"' + value.translate(_ESCAPES) + '"'


def _script(args: Sequence[str]) -> str:
    return " ".join(";" if arg == ";" and args[0] != "respawn-pane" else _quote(arg)
                    for arg in args)


def _matches(left: str, right: str) -> str:
    return f"#{{==:{left},{right}}}"


class _Tmux:
    def __init__(self) -> None:
        parts = os.environ.get("TMUX", "").rsplit(",", 2)
        self.pane = os.environ.get("TMUX_PANE", "")
        if (len(parts) != 3 or not parts[0] or not re.fullmatch(r"[1-9][0-9]*", parts[1])
                or not re.fullmatch(r"%[0-9]+", self.pane)):
            raise RuntimeError("Sessions requires a calling tmux pane and server")
        self.socket = Path(parts[0]).resolve()
        self.pid = parts[1]
        self.command = ("tmux", "-N", "-S", str(self.socket))
        self.server_matches = _matches("#{pid}", self.pid)

    def run(self, *args: str, optional: bool = False) -> str:
        # Apply the server check in the same queue as each mutation. A socket
        # can be replaced while Sloon holds its own advisory lock.
        if args[0] not in _READ_COMMANDS or ";" in args:
            args = ("if-shell", "-F", self.server_matches, _script(args),
                    f"display-message -p {_STALE}")
        try:
            result = subprocess.run(
                [*self.command, *args], capture_output=True, text=True,
                errors="surrogateescape", timeout=_COMMAND_TIMEOUT,
            )
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"tmux request timed out after {_COMMAND_TIMEOUT:g}s") from error
        output = result.stdout.strip()
        if output == _STALE:
            raise RuntimeError("The calling tmux server has changed")
        if result.returncode:
            if optional:
                return ""
            raise RuntimeError(result.stderr.strip() or f"tmux {args[0]} failed")
        return output

    def format(self, target: str, expression: str) -> str:
        return self.run("display-message", "-p", "-t", target, expression, optional=True)

    def pane_window(self, pane: str) -> str:
        value = self.format(pane, "#{pane_id} #{window_id}").split()
        if len(value) == 2 and value[0] == pane:
            return value[1]
        return ""

    @contextmanager
    def serialized(self):
        # Keep the inode in place so waiters share the same lock. The file
        # contains no state and the kernel releases the lock on process exit.
        path = self.socket.with_name(self.socket.name + ".sloon.lock")
        try:
            fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            raise RuntimeError("Cannot open the Sloon tmux socket lock") from error
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077):
                raise RuntimeError("Unsafe Sloon tmux socket lock")
            deadline = time.monotonic() + _LOCK_TIMEOUT
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Timed out waiting for the Sloon tmux socket lock")
                    time.sleep(0.025)
            if self.format(self.pane, "#{pid}") != self.pid:
                raise RuntimeError("The calling tmux server has changed or is unavailable")
            yield
        finally:
            os.close(fd)

    def option(self, window: str, name: str) -> str:
        return self.run("show-options", "-wqv", "-t", window, name, optional=True)

    def set_window(self, window: str, name: str, value: str) -> None:
        self.run("set-option", "-w", "-t", window, name, value)

    def clients(self) -> list[tuple[str, str, str, str, str]]:
        rows = self.run("list-clients", "-F",
                        "#{client_name}\t#{client_tty}\t#{client_pid}\t#{session_id}\t#{window_id}")
        return [tuple(row.split("\t")) for row in rows.splitlines()]

    def calling_client(self, window: str, *, outer_only: bool = False) -> str:
        pane_ttys = set()
        if outer_only:
            pane_ttys = set(self.run("list-panes", "-a", "-F", "#{pane_tty}").splitlines())
        clients = [name for name, tty, _, _, location in self.clients()
                   if location == window and tty not in pane_ttys]
        if len(clients) != 1:
            raise RuntimeError(f"Cannot identify the calling tmux client ({len(clients)} candidates)")
        return clients[0]


def _register(tmux: _Tmux, application: str) -> str:
    window = tmux.pane_window(application) if re.fullmatch(r"%[0-9]+", application) else ""
    if not tmux.pane_window(tmux.pane) or not window:
        raise RuntimeError("Cannot register a missing tmux pane")
    prior = tmux.option(window, _APPLICATION)
    if prior == application:
        return ""
    legacy = tmux.option(window, _CONTROL)
    if any(pane and tmux.pane_window(pane) == window for pane in (prior, legacy)):
        raise RuntimeError("This tmux window already has a registered Sloon interface")
    tmux.set_window(window, _APPLICATION, application)
    return window


def register_interface(application_pane: str) -> None:
    tmux = _Tmux()
    with tmux.serialized():
        _register(tmux, application_pane)


@contextmanager
def application_interface():
    if not os.environ.get("TMUX"):
        yield
        return
    tmux = _Tmux()
    with tmux.serialized():
        window = _register(tmux, tmux.pane)
    try:
        yield
    finally:
        if window:
            # The server or window may have disappeared while the app was open.
            with suppress(RuntimeError), tmux.serialized():
                if tmux.option(window, _APPLICATION) == tmux.pane:
                    tmux.run("set-option", "-wu", "-t", window, _APPLICATION)


@dataclass(frozen=True)
class _Session:
    id: str
    name: str
    group: str
    outer: str
    marked: bool


def _sessions(tmux: _Tmux) -> list[_Session]:
    fields = ("session_id", "session_name", "session_group", _VIEW_WINDOW, _VIEW_GROUP, _RESERVATION)
    # Prefix each quoted field so an empty tmux value still has a token.
    rows = tmux.run("list-sessions", "-F", " ".join(f"x#{{q:{field}}}" for field in fields))
    found = []
    for row in rows.splitlines():
        values = [value[1:] for value in shlex.split(row)]
        if len(values) != len(fields):
            continue
        sid, name, group, outer, saved_group, reservation = values
        reserved = re.fullmatch(rf"{tmux.pid}:(@[0-9]+)", reservation)
        if reserved:
            outer = reserved[1]
        marked = bool(group and re.fullmatch(r"@[0-9]+", outer)
                      and (reserved or saved_group == group))
        found.append(_Session(sid, name, group, outer, marked))
    owner = next((entry for entry in found if entry.name == _SESSION), None)
    if owner and owner.group:
        # A previous release could be interrupted before its group option
        # was written. Verify both the generated name and live membership.
        found = [
            _Session(entry.id, entry.name, entry.group, entry.outer, True)
            if (not entry.marked and entry.group == owner.group
                and re.fullmatch(r"@[0-9]+", entry.outer)
                and entry.name == f"sloon-view-{entry.outer[1:]}")
            else entry
            for entry in found
        ]
    return found


def _windows(tmux: _Tmux, session: str) -> list[tuple[str, str]]:
    rows = tmux.run("list-windows", "-t", session, "-F", "#{window_id} #{window_name}", optional=True)
    return [tuple(row.split(" ", 1)) for row in rows.splitlines()]


def _restore_owner(tmux: _Tmux, name: str, *, links: set[str] | None = None) -> None:
    entries = _sessions(tmux)
    owner = next((entry for entry in entries if entry.name == _SESSION), None)
    others = [entry for entry in entries if entry.marked and (not owner or entry.group != owner.group)]
    # An unverifiable candidate may still link this exact worker. Fail only
    # that request, rather than allowing a duplicate or blocking the server.
    uncertain = [entry for entry in entries if not entry.marked and re.fullmatch(r"@[0-9]+", entry.outer)
                 and (not owner or entry.group != owner.group)]

    def links_worker(entry: _Session) -> bool:
        if links is not None:
            return entry.id in links
        return any(name == candidate for _, candidate in _windows(tmux, entry.id))

    if any(map(links_worker, uncertain)):
        raise RuntimeError("Cannot verify ownership of the requested Sloon worker")
    if owner and links is None:
        _reap_orphans(tmux, owner, entries)
    if links is not None and not any(map(links_worker, others)):
        return
    if not others:
        return
    groups = {entry.group for entry in others}
    if owner or len(groups) != 1:
        if any(map(links_worker, others)):
            raise RuntimeError("Cannot verify ownership of the requested Sloon worker")
        return
    keeper = others[0]
    # -t names the actual group, which is stable across a viewer rename.
    # Verify a member still exists before naming it: otherwise tmux can
    # create a fresh empty group with that name.
    create = _script(("new-session", "-d", "-E", "-t", keeper.group, "-s", _SESSION, ";",
                      "set-option", "-t", f"={_SESSION}:", "destroy-unattached", "off"))
    result = tmux.run("if-shell", "-F", "-t", f"{keeper.id}:",
                      _matches("#{session_id}", keeper.id), create, "display-message -p missing-owner")
    if result == "missing-owner":
        raise RuntimeError("The surviving Sloon group disappeared during owner recovery")


def _worker_links(tmux: _Tmux, name: str) -> tuple[str, dict[str, str]]:
    marker = _matches(f"#{{{_IDENTITY}}}", name)
    window_name = _matches("#{window_name}", name)
    pattern = f"#{{session_id}} #{{q:session_name}} #{{window_id}} #{{||:{marker},{window_name}}}"
    rows = (shlex.split(row) for row in tmux.run("list-windows", "-a", "-F", pattern).splitlines())
    matches: dict[str, dict[str, str]] = {}
    for session_id, session, window, is_worker in rows:
        if is_worker == "1":
            matches.setdefault(window, {})[session_id] = session
    if len(matches) > 1:
        raise RuntimeError("Multiple windows claim the requested Sloon worker")
    return next(iter(matches.items()), ("", {}))


def _worker(tmux: _Tmux, name: str) -> str:
    window, links = _worker_links(tmux, name)
    if window and _SESSION not in links.values():
        raise RuntimeError("The requested Sloon worker is linked outside its owner session")
    return window


def _pane_command(tmux: _Tmux, pane: str) -> tuple[str, ...]:
    return tuple(shlex.split(tmux.format(pane, "#{pane_start_command}")))


def _await_bootstrap(tmux: _Tmux, pane: str) -> None:
    deadline = time.monotonic() + 1
    while tmux.format(pane, "#{pane_dead}") != "1":
        if time.monotonic() >= deadline:
            raise RuntimeError("The Sloon bootstrap pane did not exit")
        time.sleep(0.02)


def _prepare_worker(tmux: _Tmux, name: str, workspace: Path) -> str:
    target = f"={_SESSION}:={name}"
    if tmux.format(f"={_SESSION}:", "#{session_name}") == _SESSION:
        create = ("new-window", "-d", "-t", f"={_SESSION}:", "-n", name)
    else:
        create = ("new-session", "-d", "-E", "-s", _SESSION, "-n", name)
    return tmux.run(
        *create, "-P", "-F", "#{window_id}", *_BOOTSTRAP, ";",
        "set-option", "-t", f"={_SESSION}:", "destroy-unattached", "off", ";",
        "set-option", "-w", "-t", target, "remain-on-exit", "on", ";",
        "set-option", "-w", "-t", target, "allow-rename", "off", ";",
        "set-option", "-w", "-t", target, _IDENTITY, name, ";",
        "set-option", "-w", "-t", target, _WORKSPACE_PATH, os.fsencode(workspace).hex(), ";",
        "set-option", "-wF", "-t", target, _PENDING, "#{pane_id}:#{pane_pid}",
    )


def _started_attempt(command: tuple[str, ...], attempt: str) -> bool:
    return bool(attempt and command[:2] == ("/bin/sh", "-c") and command[3:4] == (attempt,))


def _check_bootstrap(tmux: _Tmux, window: str, pending: str) -> tuple[str, bool]:
    pane, _, bootstrap_pid = pending.partition(":")
    if tmux.pane_window(pane) != window:
        raise RuntimeError("The Sloon worker bootstrap pane has been replaced")
    start = _pane_command(tmux, pane)
    if _started_attempt(start, tmux.option(window, _ATTEMPT)):
        return pane, tmux.format(pane, "#{pane_pid}") != bootstrap_pid
    if start != _BOOTSTRAP:
        raise RuntimeError("Cannot verify ownership of the Sloon worker bootstrap process")
    return pane, False


def _ensure_worker(
    tmux: _Tmux, name: str, workspace: Path, command: Sequence[str], cwd: Path,
) -> tuple[str, bool]:
    window = _worker(tmux, name)
    pending = tmux.option(window, _PENDING) if window else ""
    if window and not pending:
        if _pane_command(tmux, window) == ("",):
            raise RuntimeError("The legacy Sloon worker window contains only an unverified bootstrap pane")
        return window, False
    if pending:
        pane, started = _check_bootstrap(tmux, window, pending)
        if started:
            tmux.run("set-option", "-wu", "-t", window, _PENDING)
            return window, False

    directory = cwd.absolute()
    if not directory.is_dir() or not os.access(directory, os.X_OK):
        raise NotADirectoryError(f"Cannot enter working directory: {directory}")
    if not command or not command[0] or any("\0" in arg for arg in command):
        raise ValueError("The command must contain a nonempty executable and no NUL characters")

    if not window:
        window = _prepare_worker(tmux, name, workspace)
        pane, _, _ = tmux.option(window, _PENDING).partition(":")
        if tmux.pane_window(pane) != window:
            raise RuntimeError("Could not verify the Sloon worker bootstrap pane")
    _await_bootstrap(tmux, pane)
    attempt = uuid.uuid4().hex
    tmux.set_window(window, _ATTEMPT, attempt)
    script = (
        'cd "$1" || exit; shift; '
        'case "$1" in -*) program=$(command -v -- "$1") || exit 127; shift; '
        'case "$program" in -*) program=./$program;; esac; '
        'set -- "$program" "$@";; esac; exec "$@"'
    )
    # A literal semicolon in argv must survive tmux command parsing.
    argv = ["/bin/sh", "-c", script, attempt, str(directory), *command]
    tmux.run("respawn-pane", "-t", pane, *argv)
    tmux.run("set-option", "-wu", "-t", window, _PENDING)
    return window, True


def _attached_viewer(tmux: _Tmux, session: str, window: str) -> tuple[str, str]:
    clients = {(tty, pid) for _, tty, pid, sid, _ in tmux.clients() if sid == session}
    panes = tmux.run("list-panes", "-t", window, "-F", "#{pane_id} #{pane_tty} #{pane_pid}", optional=True)
    for row in panes.splitlines():
        pane, tty, pid = row.split(" ")
        if (tty, pid) in clients:
            return pane, pid
    return "", ""


def _attached_pane(tmux: _Tmux, session: str, window: str) -> str:
    return _attached_viewer(tmux, session, window)[0]


def _discard_viewer(tmux: _Tmux, view: _Session, owner: _Session) -> None:
    if view.id == owner.id or not view.group or view.group != owner.group:
        return
    owner_exists = f"#{{S:#{{?{_matches('#{session_id}', owner.id)},1,}}}}"
    # Check that the exact viewer is still detached and a worker-owning
    # session still exists in the same server queue as the deletion.
    condition = f"#{{&&:{_matches('#{session_id}', view.id)},#{{&&:{owner_exists},{_matches('#{session_attached}', '0')}}}}}"
    tmux.run("if-shell", "-F", "-t", f"{view.id}:", condition,
             f"kill-session -t {view.id}", optional=True)


def _reap_orphans(tmux: _Tmux, owner: _Session, entries: Sequence[_Session]) -> None:
    candidates = [entry for entry in entries if entry.marked and entry.group == owner.group]
    if not candidates:
        return
    windows = set(tmux.run("list-windows", "-a", "-F", "#{window_id}").splitlines())
    for view in candidates:
        if view.outer not in windows:
            try:
                _discard_viewer(tmux, view, owner)
            except RuntimeError:
                # Cleanup of an abandoned interface does not gate another
                # request. Its reservation stays available for the next pass.
                continue


def _viewer_command(tmux: _Tmux, session: str) -> tuple[str, ...]:
    return ("/usr/bin/env", "-u", "TMUX", "-u", "TMUX_PANE", *tmux.command,
            "attach-session", "-E", "-t", session)


def _remove_dead_viewer(tmux: _Tmux, window: str, pane: str, session: str) -> None:
    if tmux.pane_window(pane) != window or _pane_command(tmux, pane) != _viewer_command(tmux, session):
        return
    pid = tmux.format(pane, "#{pane_pid}")
    if not pid.isdecimal():
        return
    dead = _matches("#{pane_dead}", "1")
    verified = f"#{{&&:{_matches('#{window_id}', window)},#{{&&:{dead},{_matches('#{pane_pid}', pid)}}}}}"
    tmux.run("if-shell", "-F", "-t", pane, verified, f"kill-pane -t {pane}", optional=True)


def _publish(tmux: _Tmux, window: str, session: str, pane: str) -> None:
    tmux.run("set-option", "-p", "-t", pane, "remain-on-exit", "off")
    tmux.set_window(window, _VIEW, f"{session} {pane}")


def _configure_viewer(tmux: _Tmux, sid: str, outer: str) -> None:
    target = f"{sid}:"
    tmux.run(
        "set-option", "-t", target, _VIEW_WINDOW, outer, ";",
        "set-option", "-F", "-t", target, _VIEW_GROUP, "#{session_group}", ";",
        "set-option", "-t", target, "status", "off", ";",
        "set-option", "-t", target, "prefix", "None", ";",
        "set-option", "-t", target, "prefix2", "None", ";",
        "set-option", "-t", target, "key-table", "sloon-viewer", ";",
        "set-option", "-t", target, "mouse", "off", ";",
        "set-option", "-t", target, "detach-on-destroy", "on", ";",
        "set-hook", "-t", target, "client-attached",
        f"set-option -t {sid}: destroy-unattached keep-last",
    )


def _present(tmux: _Tmux, window: str, worker: str, role: str) -> None:
    version = re.match(r"(\d+)\.(\d+)", tmux.format(window, "#{version}"))
    if not version or tuple(map(int, version.groups())) < (3, 4):
        raise RuntimeError("Embedded Sloon sessions require tmux 3.4 or newer")
    if tmux.pane_window(tmux.pane) != window or tmux.option(window, role) != tmux.pane:
        raise RuntimeError("The registered Sloon interface pane disappeared")

    entries = _sessions(tmux)
    owner = next((entry for entry in entries if entry.name == _SESSION), None)
    if not owner:
        raise RuntimeError("The Sloon worker owner disappeared")
    candidates = [entry for entry in entries if entry.marked and entry.outer == window
                  and entry.group == owner.group and entry.id != owner.id]
    for view in candidates:
        pane = _attached_pane(tmux, view.id, window)
        if pane:
            tmux.run("select-window", "-t", f"{view.id}:{worker}")
            if tmux.option(window, _VIEW) != f"{view.id} {pane}":
                _publish(tmux, window, view.id, pane)
            return
        _discard_viewer(tmux, view, owner)
    prior = tmux.option(window, _VIEW).split()
    if len(prior) == 2 and re.fullmatch(r"\$[0-9]+", prior[0]) and re.fullmatch(r"%[0-9]+", prior[1]):
        _remove_dead_viewer(tmux, window, prior[1], prior[0])

    name = f"sloon-view-{window[1:]}"
    session = tmux.run(
        "new-session", "-d", "-E", "-t", _SESSION, "-s", name,
        "-e", f"{_RESERVATION}={tmux.pid}:{window}", "-P", "-F", "#{session_id}", ";",
        "set-option", "-t", f"={name}:", "destroy-unattached", "off",
    )
    view = next((entry for entry in _sessions(tmux) if entry.id == session and entry.marked), None)
    if not view:
        raise RuntimeError("Could not establish the Sloon viewer group")
    # The first join creates the group, so refresh the owner's membership.
    current_owner = next((entry for entry in _sessions(tmux) if entry.id == owner.id), None)
    if not current_owner or current_owner.group != view.group:
        raise RuntimeError("Could not verify the Sloon viewer's worker group")
    pane = ""
    try:
        _configure_viewer(tmux, session, window)
        tmux.run("select-window", "-t", f"{session}:{worker}")
        split, size = ("-dfh", "35%") if role == _APPLICATION else ("-dv", "64%")
        pane = tmux.run(
            "split-window", split, "-l", size, "-t", tmux.pane, "-P", "-F", "#{pane_id}",
            *_viewer_command(tmux, session),
        )
        tmux.run("set-option", "-p", "-t", pane, "remain-on-exit", "off", optional=True)
        deadline = time.monotonic() + _ATTACH_TIMEOUT
        while _attached_pane(tmux, session, window) != pane:
            if time.monotonic() >= deadline or tmux.pane_window(pane) != window:
                raise RuntimeError("The nested tmux client could not attach")
            time.sleep(0.025)
        displayed = tmux.format(f"{session}:", "#{window_id}")
        if displayed != worker:
            if displayed:
                close = _close_worker_view(tmux, view, displayed)
                if close:
                    tmux.run(*close[:-1])
            raise RuntimeError("The requested Sloon worker disappeared during attachment")
        _publish(tmux, window, session, pane)
    except RuntimeError:
        _discard_viewer(tmux, view, current_owner)
        if pane:
            _remove_dead_viewer(tmux, window, pane, session)
        raise


def _workspace_digest(workspace: Path) -> str:
    return hashlib.sha256(os.fsencode(workspace)).hexdigest()


def _worker_name(workspace: Path, node_id: int) -> str:
    label = re.sub(r"[^\w-]", "-", workspace.name)[:40].strip("-") or "workspace"
    return f"{label}-{node_id}-{_workspace_digest(workspace)}"


def _interface_role(tmux: _Tmux, window: str) -> str | None:
    return next((role for role in (_APPLICATION, _CONTROL)
                 if tmux.option(window, role) == tmux.pane), None)


def execute(workspace_path: Path, node_id: int, command: Sequence[str], cwd: Path) -> None:
    tmux = _Tmux()
    workspace = workspace_path.resolve()
    name = _worker_name(workspace, node_id)
    with tmux.serialized():
        origin = tmux.pane_window(tmux.pane)
        if not origin:
            raise RuntimeError("Cannot find the calling tmux pane")
        role = _interface_role(tmux, origin)
        _restore_owner(tmux, name)
        worker, created = _ensure_worker(tmux, name, workspace, command, cwd)
        if not created and not tmux.option(worker, _WORKSPACE_PATH):
            tmux.set_window(worker, _WORKSPACE_PATH, os.fsencode(workspace).hex())
        if role:
            _present(tmux, origin, worker, role)
        elif not created:
            client = tmux.calling_client(origin)
            tmux.run("switch-client", "-E", "-c", client, "-t", f"={_SESSION}:{worker}")


_OWNERSHIP_CONFLICT = "Cannot verify ownership of the requested Sloon worker"


def _verified_worker_links(
    entries: Sequence[_Session], links: set[str],
) -> tuple[_Session | None, list[_Session]]:
    owner = next((entry for entry in entries if entry.name == _SESSION), None)
    if owner and owner.id not in links:
        raise RuntimeError(_OWNERSHIP_CONFLICT)
    views = [entry for entry in entries if entry.id in links and entry != owner]
    if any(not view.marked for view in views):
        raise RuntimeError(_OWNERSHIP_CONFLICT)
    group = owner.group if owner else next((view.group for view in views), "")
    verified_links = {view.id for view in views if view.group == group}
    if owner:
        verified_links.add(owner.id)
    if verified_links != links:
        raise RuntimeError(_OWNERSHIP_CONFLICT)
    return owner, views


def _worker_inventory(
    tmux: _Tmux, known_workspaces: Sequence[Path] = (),
) -> dict[str, tuple[Worker, set[str]]]:
    entries = _sessions(tmux)
    identity = f"#{{?{_IDENTITY},#{{{_IDENTITY}}},#{{window_name}}}}"
    fields = (
        "#{session_id}", "#{window_id}", identity, "#{window_panes}",
        "#{pane_id}", "#{pane_pid}", "#{pane_dead}", "#{remain-on-exit}",
        f"#{{{_IDENTITY}}}", f"#{{{_ATTEMPT}}}", f"#{{{_PENDING}}}",
        f"#{{{_WORKSPACE_PATH}}}", "#{pane_start_command}",
    )
    # tmux emits a row for each link to a window. Keep all links for
    # ownership checks, but parse each window's worker data just once.
    candidates = {}
    links: dict[str, set[str]] = {}
    name_filter = f"#{{m/r:-[0-9]+-[0-9a-f]+$,{identity}}}"
    rows = tmux.run("list-panes", "-a", "-f", name_filter, "-F", "\t".join(fields))
    for row in rows.split("\n"):
        values = row.split("\t", len(fields) - 1)
        if len(values) != len(fields):
            continue
        sid, window, *details = values
        links.setdefault(window, set()).add(sid)
        candidates.setdefault(window, details)

    paths = {_workspace_digest(path): path for path in known_workspaces}
    parsed = {}
    for window, details in candidates.items():
        name, count, pane, pid, dead, retain, marker, attempt, pending, encoded, start = details
        match = _WORKER_ID.fullmatch(name)
        if not match or count != "1" or not pid.isdecimal() or dead not in {"0", "1"}:
            continue
        try:
            _verified_worker_links(entries, links[window])
            command = tuple(shlex.split(start))
            label, node, digest = match.groups()
            node_id = int(node)
        except (RuntimeError, ValueError):
            continue
        if marker:
            reserved_pane, _, reserved_pid = pending.partition(":")
            if not _started_attempt(command, attempt) or (
                pending and (pane != reserved_pane or pid == reserved_pid)
            ):
                continue
        elif pending or retain != "on" or command in ((), ("",), _BOOTSTRAP):
            continue
        if encoded:
            try:
                path = Path(os.fsdecode(bytes.fromhex(encoded)))
                if path.is_absolute() and _workspace_digest(path) == digest:
                    paths[digest] = path
            except ValueError:
                pass
        parsed[window] = name, label, node_id, digest, pane, pid, dead, attempt

    found = {}
    for window, (name, label, node_id, digest, pane, pid, dead, attempt) in parsed.items():
        path = paths.get(digest)
        found[window] = (
            Worker(
                workspace_path=path, workspace_name=path.name if path else label,
                node_id=node_id, running=dead == "0", _server_socket=tmux.socket,
                _server_pid=tmux.pid, _identity=name, _attempt=attempt,
                _window_id=window, _pane_id=pane, _pane_pid=pid,
            ),
            links[window],
        )
    return found


def list_workers(*, known_workspaces: Sequence[Path] = ()) -> tuple[Worker, ...]:
    if not os.environ.get("TMUX"):
        return ()
    tmux = _Tmux()
    if tmux.format(tmux.pane, "#{pid}") != tmux.pid:
        raise RuntimeError("The calling tmux server has changed or is unavailable")
    inventory = _worker_inventory(tmux, tuple(path.resolve() for path in known_workspaces))
    if tmux.format(tmux.pane, "#{pid}") != tmux.pid:
        raise RuntimeError("The calling tmux server has changed or is unavailable")
    return tuple(sorted((worker for worker, _ in inventory.values()),
                        key=lambda worker: (worker.workspace_name.casefold(),
                                            worker.node_id, worker._identity)))


_WORKER_UNAVAILABLE = "The selected Sloon session has closed or is no longer available"


def _verify_worker_server(tmux: _Tmux, worker: Worker) -> None:
    if (tmux.socket, tmux.pid) != (worker._server_socket, worker._server_pid):
        raise RuntimeError(_WORKER_UNAVAILABLE)


def _existing_worker_links(tmux: _Tmux, worker: Worker) -> set[str]:
    entry = _worker_inventory(tmux).get(worker._window_id)
    if entry is None:
        raise RuntimeError(_WORKER_UNAVAILABLE)
    current, links = entry
    if (current._identity, current._attempt, current._pane_id, current._pane_pid) != (
        worker._identity, worker._attempt, worker._pane_id, worker._pane_pid
    ):
        raise RuntimeError(_WORKER_UNAVAILABLE)
    return links


def attach_worker(worker: Worker) -> None:
    tmux = _Tmux()
    _verify_worker_server(tmux, worker)
    with tmux.serialized():
        origin = tmux.pane_window(tmux.pane)
        role = _interface_role(tmux, origin) if origin else None
        if role is None:
            raise RuntimeError("The calling pane is not a registered Sloon interface")
        links = _existing_worker_links(tmux, worker)
        _restore_owner(tmux, worker._identity, links=links)
        _present(tmux, origin, worker._window_id, role)


def kill_worker(worker: Worker) -> None:
    tmux = _Tmux()
    _verify_worker_server(tmux, worker)
    with tmux.serialized():
        links = _existing_worker_links(tmux, worker)
        _kill_window(tmux, worker._window_id, worker._identity, links, expected=worker)


def _killable_pane(tmux: _Tmux, window: str, name: str) -> tuple[str, str, str]:
    fields = tmux.run("list-panes", "-t", window, "-F", "#{pane_id} #{pane_pid}").split()
    if len(fields) != 2:
        raise RuntimeError(_OWNERSHIP_CONFLICT)
    pane, pid = fields
    identity = tmux.option(window, _IDENTITY)
    pending = tmux.option(window, _PENDING)
    start = _pane_command(tmux, pane)
    if identity == name:
        if pending:
            bootstrap, started = _check_bootstrap(tmux, window, pending)
            verified = bootstrap == pane and (started or pending == f"{pane}:{pid}")
        else:
            verified = _started_attempt(start, tmux.option(window, _ATTEMPT))
        marker = _matches(f"#{{{_IDENTITY}}}", name)
    else:
        # Legacy workers were identified by their exact name in the owner.
        verified = (not identity and not pending and start not in ((), ("",), _BOOTSTRAP)
                    and tmux.option(window, "remain-on-exit") == "on")
        marker = f"#{{&&:{_matches(f'#{{{_IDENTITY}}}', '')},{_matches('#{window_name}', name)}}}"
    if not verified or not pid.isdecimal():
        raise RuntimeError(_OWNERSHIP_CONFLICT)
    return pane, pid, marker


def _close_worker_view(tmux: _Tmux, view: _Session, worker: str) -> tuple[str, ...]:
    if tmux.format(f"{view.id}:", "#{window_id}") != worker:
        return ()
    pane, pid = _attached_viewer(tmux, view.id, view.outer)
    if not pane:
        return ()
    process = f"#{{&&:{_matches('#{window_id}', view.outer)},{_matches('#{pane_pid}', pid)}}}"
    close = _script(("if-shell", "-F", "-t", pane, process, f"kill-pane -t {pane}"))
    client_matches = f"#{{&&:{_matches('#{client_pid}', pid)},{_matches('#{session_id}', view.id)}}}"
    client = f"#{{L:#{{?{client_matches},1,}}}}"
    displaying = f"#{{&&:{_matches('#{window_id}', worker)},{client}}}"
    return ("if-shell", "-F", "-t", f"{view.id}:", displaying, close, ";")


def kill(
    workspace_path: Path,
    node_id: int,
    *,
    delegated_node_id: int | None = None,
) -> None:
    tmux = _Tmux()
    workspace = workspace_path.resolve()
    name = _worker_name(workspace, node_id)
    with tmux.serialized():
        window, links = _worker_links(tmux, name)
        if not window and delegated_node_id is not None and delegated_node_id != node_id:
            name = _worker_name(workspace, delegated_node_id)
            window, links = _worker_links(tmux, name)
        if not window:
            return
        _kill_window(tmux, window, name, set(links))


def _kill_window(
    tmux: _Tmux, window: str, name: str, links: set[str], *, expected: Worker | None = None,
) -> None:
    owner, views = _verified_worker_links(_sessions(tmux), links)
    pane, pid, marker = _killable_pane(tmux, window, name)
    if expected is not None:
        if (pane, pid) != (expected._pane_id, expected._pane_pid):
            raise RuntimeError(_WORKER_UNAVAILABLE)
        if expected._attempt and not re.fullmatch(r"[0-9a-f]{32}", expected._attempt):
            raise RuntimeError(_OWNERSHIP_CONFLICT)
        attempt = _matches(f"#{{{_ATTEMPT}}}", expected._attempt)
        marker = f"#{{&&:{marker},{attempt}}}"
    verified_links = set(links)
    if owner is None:
        group = views[0].group
        _restore_owner(tmux, name, links=verified_links)
        owner = next((entry for entry in _sessions(tmux) if entry.name == _SESSION), None)
        if owner is None or owner.group != group:
            raise RuntimeError(_OWNERSHIP_CONFLICT)
        verified_links.add(owner.id)

    # Build the set of linked session IDs using only stable tmux IDs.
    # Verify it alongside the process and window identity in the server
    # queue before closing any panes or removing the window.
    linked = f"#{{S:#{{W:#{{?{_matches('#{window_id}', window)},#{{session_id}}|,}}}}}}"
    snapshot = tmux.format(window, linked)
    if set(snapshot.rstrip("|").split("|")) != verified_links:
        raise RuntimeError(_OWNERSHIP_CONFLICT)
    checks = (
        _matches("#{window_id}", window),
        _matches("#{window_panes}", "1"),
        _matches("#{pane_id}", pane),
        _matches("#{pane_pid}", pid),
        _matches(linked, snapshot),
        marker,
    )
    condition = checks[-1]
    for check in reversed(checks[:-1]):
        condition = f"#{{&&:{check},{condition}}}"
    commands = []
    for view in views:
        commands.extend(_close_worker_view(tmux, view, window))
    commands.extend(("kill-window", "-t", window))
    result = tmux.run("if-shell", "-F", "-t", pane, condition, _script(commands),
                      "display-message -p sloon-worker-ownership-changed")
    if result == "sloon-worker-ownership-changed":
        raise RuntimeError(_OWNERSHIP_CONFLICT)
