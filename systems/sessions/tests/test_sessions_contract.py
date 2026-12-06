from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
from threading import Barrier
import time

import pytest

from systems.sessions import execute


SESSION = "sloon-sessions"
ROOT = Path(__file__).resolve().parents[3]
CONSUMER = (
    "import json, sys; from pathlib import Path; from systems.sessions import execute; "
    "workspace, node, cwd, *argv = json.loads(sys.argv[1]); "
    "assert execute(Path(workspace), node, argv, Path(cwd)) is None"
)
KILL_CONSUMER = (
    "import json, sys; from pathlib import Path; from systems.sessions import kill; "
    "workspace, node, options = json.loads(sys.argv[1]); "
    "assert kill(Path(workspace), node, **options) is None"
)


def eventually(check):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.02)
    pytest.fail("Timed out waiting for tmux or the pane process")


class Tmux:
    def __init__(self, socket):
        self.prefix = ["tmux", "-S", str(socket), "-f", "/dev/null"]
        self.env = {key: value for key, value in os.environ.items()
                    if key not in {"TMUX", "TMUX_PANE"}}
        self.env["TERM"] = "xterm"
        self.clients = []
        self.shell = Path(socket).with_suffix(".test-shell")
        # A grouped session briefly spawns a default login shell on 3.7b.
        # Keep audit shells identifiable and finite on the private server.
        self.shell.write_text(
            "#!/bin/sh\n"
            'printf "%s %s\\n" "$$" "$TMUX" >> "$0.starts"\n'
            '[ "$#" -gt 0 ] || exit 0\n'
            'exec /bin/sh "$@"\n'
        )
        self.shell.chmod(0o700)

    def run(self, *args, check=True):
        return subprocess.run(
            [*self.prefix, *args], env=self.env, check=check,
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()

    def new_session(self, name):
        self.run("new-session", "-d", "-s", name, "-n", "home", "/bin/sh", ";",
                 "set-option", "-g", "default-shell", str(self.shell))

    def attach(self, session):
        master, slave = pty.openpty()
        tty = os.ttyname(slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        try:
            client = subprocess.Popen(
                [*self.prefix, "attach-session", "-t", f"={session}"],
                env=self.env, stdin=slave, stdout=slave, stderr=slave,
            )
        finally:
            os.close(slave)
        self.clients.append((client, master))
        eventually(lambda: self.client_location(tty))
        return tty

    def client_location(self, tty):
        for line in self.run(
            "list-clients", "-F", "#{client_name}\t#{session_name}:#{window_name}"
        ).splitlines():
            client, location = line.split("\t")
            if client == tty:
                return location
        return None

    def consumer_env(self, source):
        pane, socket, pid, session_id = self.run(
            "display-message", "-p", "-t", source if source.startswith("%") else f"={source}:",
            "#{pane_id} #{socket_path} #{pid} #{session_id}",
        ).split()
        return {**self.env, "TMUX": f"{socket},{pid},{session_id[1:]}", "TMUX_PANE": pane}

    def execute(self, workspace, node, command, cwd, *, source="origin", check=True):
        return self.request(CONSUMER, [str(workspace), node, str(cwd), *command], source, check)

    def kill(self, workspace, node, *, source="origin", check=True, **options):
        return self.request(KILL_CONSUMER, [str(workspace), node, options], source, check)

    def request(self, script, payload, source, check):
        result = subprocess.run(
            [sys.executable, "-c", script, json.dumps(payload)], cwd=ROOT,
            env=self.consumer_env(source), capture_output=True,
            text=True, timeout=5,
        )
        if check:
            assert result.returncode == 0, result.stderr
        return result

    def windows(self):
        return dict(line.split(" ", 1) for line in self.run(
            "list-windows", "-t", f"={SESSION}", "-F", "#{window_id} #{window_name}",
        ).splitlines())

    def dead(self, window):
        return self.run("display-message", "-p", "-t", window, "#{pane_dead}") == "1"


@pytest.fixture
def tmux():
    if shutil.which("tmux") is None:
        pytest.skip("tmux is required for the Sessions contract tests")
    # Keep the isolated socket under the Unix-domain socket path length limit.
    with tempfile.TemporaryDirectory(prefix="sloon-test-", dir="/tmp") as directory:
        server = Tmux(Path(directory) / "tmux.sock")
        try:
            server.new_session("origin")
            assert server.run("list-sessions", "-F", "#{session_name}") == "origin"
            yield server
        finally:
            server.run("kill-server", check=False)
            for client, master in server.clients:
                os.close(master)
                try:
                    client.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    client.kill()
                    client.wait(timeout=5)


@pytest.mark.parametrize("command", [("/bin/sleep", "60"), ("/bin/false",)])
def test_kill_running_or_exited_worker_and_execute_fresh(tmux, tmp_path, command):
    caller = tmux.attach("origin")
    tmux.execute(tmp_path, 1, command, tmp_path)
    window, = tmux.windows()
    if command[0] == "/bin/false":
        eventually(lambda: tmux.dead(window))
    else:
        assert not tmux.dead(window)

    tmux.kill(tmp_path, 1)
    tmux.kill(tmp_path, 1)
    assert tmux.run("list-sessions", "-F", "#{session_name}") == "origin"
    assert tmux.client_location(caller) == "origin:home"
    tmux.execute(tmp_path, 1, ("/bin/sleep", "60"), tmp_path)
    fresh, = tmux.windows()
    assert fresh != window
    assert not tmux.dead(fresh)


def test_kill_missing_worker_leaves_no_tmux_resources(tmux, tmp_path):
    before = tmux.run("list-windows", "-a", "-F", "#{session_id} #{window_id}")
    tmux.kill(tmp_path, 1)
    assert tmux.run("list-windows", "-a", "-F", "#{session_id} #{window_id}") == before


def test_kill_prefers_the_requested_worker_before_trying_the_delegate(tmux, tmp_path):
    tmux.execute(tmp_path, 1, ("/bin/sleep", "60"), tmp_path)
    tmux.execute(tmp_path, 2, ("/bin/sleep", "60"), tmp_path)
    _, delegated = tmux.windows()

    tmux.kill(tmp_path, 1, delegated_node_id=2)
    assert set(tmux.windows()) == {delegated}
    tmux.kill(tmp_path, 3, delegated_node_id=2)
    assert tmux.run("list-sessions", "-F", "#{session_name}") == "origin"


def test_concurrent_execute_and_kill_serialize(tmux, tmp_path):
    barrier = Barrier(2)

    def launch():
        barrier.wait()
        tmux.execute(tmp_path, 1, ("/bin/sleep", "60"), tmp_path)

    def terminate():
        barrier.wait()
        tmux.kill(tmp_path, 1)

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(launch), pool.submit(terminate)]
        for request in requests:
            request.result(timeout=10)
    owners = tmux.run("list-sessions", "-F", "#{session_name}").splitlines()
    if SESSION in owners:
        window, = tmux.windows()
        assert not tmux.dead(window)
    tmux.kill(tmp_path, 1)
    assert tmux.run("list-sessions", "-F", "#{session_name}") == "origin"


@pytest.mark.parametrize("conflict", ["duplicate", "external-link", "replacement", "extra-pane"])
def test_kill_refuses_ambiguous_worker_resources(tmux, tmp_path, conflict):
    tmux.new_session("unrelated")
    tmux.execute(tmp_path, 1, ("/bin/sleep", "60"), tmp_path)
    ((window, name),) = tmux.windows().items()
    if conflict == "duplicate":
        tmux.run("new-window", "-d", "-t", "unrelated:", "-n", name, "/bin/sleep", "60")
    elif conflict == "external-link":
        tmux.run("link-window", "-d", "-s", window, "-t", "unrelated:")
    elif conflict == "replacement":
        tmux.run("respawn-pane", "-k", "-t", window, "/bin/sleep", "60")
    else:
        tmux.run("split-window", "-d", "-t", window, "/bin/sleep", "60")
    before = tmux.run("list-panes", "-a", "-F", "#{session_id} #{window_id} #{pane_id} #{pane_pid}")
    result = tmux.kill(tmp_path, 1, check=False)
    assert result.returncode
    assert "ownership" in result.stderr or "Multiple windows claim" in result.stderr
    assert tmux.run("list-panes", "-a", "-F", "#{session_id} #{window_id} #{pane_id} #{pane_pid}") == before


def test_launch_leaves_focus_and_survives_consumer_then_reuses_live_window(tmux, tmp_path):
    caller = tmux.attach("origin")
    tmux.new_session("unrelated")
    other = tmux.attach("unrelated")
    release, completed = tmp_path / "release", tmp_path / "completed"
    command = [
        sys.executable, "-c",
        "import time; from pathlib import Path; "
        "exec('while not Path(\"release\").exists(): time.sleep(0.02)'); "
        "Path('completed').touch()",
    ]

    tmux.execute(tmp_path, 107, command, tmp_path)
    (window, name), = tmux.windows().items()
    assert tmux.client_location(caller) == "origin:home"
    assert tmux.client_location(other) == "unrelated:home"
    assert not completed.exists()
    assert not tmux.dead(window)
    pane_pid = tmux.run("display-message", "-p", "-t", window, "#{pane_pid}")

    tmux.execute(tmp_path, 107, ["/bin/false"], tmp_path / "missing")
    assert tmux.client_location(caller) == f"{SESSION}:{name}"
    assert tmux.client_location(other) == "unrelated:home"
    assert tmux.windows() == {window: name}
    assert tmux.run("display-message", "-p", "-t", window, "#{pane_pid}") == pane_pid
    release.touch()
    eventually(completed.exists)
    eventually(lambda: tmux.dead(window))


@pytest.mark.parametrize("command", [("/usr/bin/true",), ("/usr/bin/false",)])
def test_immediate_exit_is_retained_and_user_removal_allows_recreation(tmux, tmp_path, command):
    caller = tmux.attach("origin")
    tmux.run("set-option", "-g", "destroy-unattached", "on")
    tmux.run("set-option", "-t", "origin:", "destroy-unattached", "off")
    tmux.run("set-option", "-gw", "remain-on-exit", "off")
    tmux.execute(tmp_path, 7, command, tmp_path)
    (window, name), = tmux.windows().items()
    eventually(lambda: tmux.dead(window))
    assert tmux.client_location(caller) == "origin:home"
    tmux.execute(tmp_path, 7, ["/bin/sh"], tmp_path)
    assert tmux.client_location(caller) == f"{SESSION}:{name}"
    assert tmux.dead(window)
    tmux.run("switch-client", "-c", caller, "-t", "origin")
    tmux.run("kill-window", "-t", window)
    assert SESSION not in tmux.run("list-sessions", "-F", "#{session_name}").splitlines()
    tmux.execute(tmp_path, 7, command, tmp_path)
    (new_window, new_name), = tmux.windows().items()
    assert new_window != window
    assert new_name == name
    eventually(lambda: tmux.dead(new_window))


def test_identity_uses_normalized_workspace_and_node_and_ignores_cwd(tmux, tmp_path):
    caller = tmux.attach("origin")
    workspace = tmp_path / "first" / "sloon-dev"
    workspace.mkdir(parents=True)
    tmux.execute(workspace, 107, ["/usr/bin/true"], tmp_path)
    (first_window, first_name), = tmux.windows().items()
    assert re.fullmatch(r"sloon-dev-107-[0-9a-f]{6,}", first_name)
    alias = Path(os.path.relpath(workspace / ".." / "sloon-dev", ROOT))
    tmux.execute(alias, 107, ["/usr/bin/false"], tmp_path / "missing")
    assert tmux.client_location(caller) == f"{SESSION}:{first_name}"
    assert tmux.windows() == {first_window: first_name}

    tmux.run("switch-client", "-c", caller, "-t", "origin")
    tmux.execute(tmp_path / "second" / "sloon-dev", 107, ["/usr/bin/true"], tmp_path)
    tmux.execute(workspace, 108, ["/usr/bin/true"], tmp_path)
    assert len(tmux.windows()) == 3
    tmux.run("kill-window", "-t", first_window)
    tmux.execute(workspace, 107, ["/usr/bin/true"], tmp_path)
    assert first_name in tmux.windows().values()
    assert first_window not in tmux.windows()
    assert tmux.client_location(caller) == "origin:home"


def test_arguments_and_working_directory_are_literal(tmux, tmp_path):
    tmux.attach("origin")
    cwd = tmp_path / "cwd #{session_name} '$HOME' \\"
    cwd.mkdir()
    args = ["", "two words", "$HOME", "`echo expanded`", "a'\"\\b", ";", "end;",
            "\\;", "line\nnext", "\t", "#{session_name}", "#(echo expanded)", "~", "☃"]
    command = [
        sys.executable, "-c",
        "import json, os, sys; from pathlib import Path; "
        "Path('result').write_text(json.dumps([os.getcwd(), sys.argv[1:], os.isatty(0)]))",
        *args,
    ]
    tmux.execute(tmp_path, 1, command, cwd)
    (window,) = tmux.windows()
    eventually(lambda: tmux.dead(window))
    assert json.loads((cwd / "result").read_text()) == [str(cwd.resolve()), args, True]


def test_single_executable_from_inside_a_real_pane(tmux, tmp_path):
    caller = tmux.attach("origin")
    tmux.new_session("unrelated")
    other = tmux.attach("unrelated")
    executable = tmp_path / "-program with spaces"
    executable.write_text("#!/bin/sh\nprintf launched > outcome\n")
    executable.chmod(0o700)
    payload = json.dumps([str(tmp_path), 1, str(tmp_path), "-program with spaces"])
    invoke = shlex.join([sys.executable, "-c", CONSUMER, payload])
    # Include this directory in the pane's PATH before the shared session is
    # created. The shell executing the consumer remains open after the call.
    pane = tmux.run("display-message", "-p", "-t", "origin:", "#{pane_id}")
    path = f"{tmp_path}:{os.environ['PATH']}"
    command = f"cd {shlex.quote(str(ROOT))} && PATH={shlex.quote(path)} {invoke}"
    tmux.run("send-keys", "-t", pane, "-l", command)
    tmux.run("send-keys", "-t", pane, "Enter")
    outcome = tmp_path / "outcome"
    try:
        eventually(outcome.exists)
    except pytest.fail.Exception:
        pytest.fail(tmux.run("capture-pane", "-p", "-t", pane))
    assert outcome.read_text() == "launched"
    assert tmux.client_location(caller) == "origin:home"
    assert tmux.client_location(other) == "unrelated:home"

    tmux.run("send-keys", "-t", pane, "-l", command)
    tmux.run("send-keys", "-t", pane, "Enter")
    (name,) = tmux.windows().values()
    eventually(lambda: tmux.client_location(caller) == f"{SESSION}:{name}")
    assert tmux.client_location(other) == "unrelated:home"


def test_concurrent_first_launch_creates_exactly_one_window_and_process(tmux, tmp_path):
    callers = ["origin", *(f"caller-{index}" for index in range(7))]
    for source in callers[1:]:
        tmux.new_session(source)
    for source in callers:
        tmux.attach(source)
    barrier = Barrier(len(callers))
    command = [
        sys.executable, "-c", "with open('launches', 'a') as output: output.write('once\\n')",
    ]

    def request(source):
        barrier.wait(timeout=5)
        tmux.execute(tmp_path, 1, command, tmp_path, source=source)

    with ThreadPoolExecutor(max_workers=len(callers)) as pool:
        list(pool.map(request, callers))

    (window,) = tmux.windows()
    eventually(lambda: tmux.dead(window))
    assert (tmp_path / "launches").read_text() == "once\n"


def test_ambiguous_client_and_failed_creation_are_reported(tmux, tmp_path):
    first = tmux.attach("origin")
    result = tmux.execute(tmp_path, 1, ["/usr/bin/true"], tmp_path / "missing", check=False)
    assert result.returncode != 0
    assert "missing" in result.stderr
    assert tmux.run("list-sessions", "-F", "#{session_name}") == "origin"
    tmux.execute(tmp_path, 1, ["/usr/bin/true"], tmp_path)
    second = tmux.attach("origin")
    result = tmux.execute(tmp_path, 1, ["/usr/bin/true"], tmp_path, check=False)
    assert result.returncode != 0
    assert "client" in result.stderr
    assert tmux.client_location(first) == tmux.client_location(second) == "origin:home"


def test_outside_tmux_is_unsupported(monkeypatch, tmp_path):
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.delenv("TMUX_PANE", raising=False)
    with pytest.raises(RuntimeError, match="tmux"):
        execute(tmp_path, 1, ["/usr/bin/true"], tmp_path)
