"""Resolve worker metadata and display the session switcher."""

from collections import defaultdict
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from systems.nodes import Nodes, NodesError
from systems.sessions import Worker, attach_worker
from systems.storage import Storage


@dataclass(frozen=True)
class SessionEntry:
    worker: Worker
    title: str
    containers: tuple[str, ...] = ()

    @property
    def search_text(self) -> str:
        return " ".join((self.title, self.worker.workspace_name, *self.containers)).casefold()

    def render(self) -> Text:
        result = Text("● " if self.worker.running else "○ ",
                      style="green" if self.worker.running else "grey50")
        result.append(self.title, style="bold")
        result.append("  " + " › ".join((self.worker.workspace_name, *self.containers)), style="dim")
        result.append("  running" if self.worker.running else "  exited", style="dim")
        return result


def _title(node_id: int, properties: dict[str, str], fallback: str) -> str:
    return " ".join(properties.get("title", "").split()) or f"{fallback} #{node_id}"


def resolve_entries(workers: Sequence[Worker]) -> tuple[SessionEntry, ...]:
    entries = [SessionEntry(worker, f"Node #{worker.node_id}") for worker in workers]
    workspaces: dict[Path, list[int]] = defaultdict(list)
    for index, worker in enumerate(workers):
        if worker.workspace_path is not None:
            workspaces[worker.workspace_path].append(index)
    for path, indexes in workspaces.items():
        try:
            with closing(Storage.open(path, read_only=True)) as storage:
                connection = storage.connection()
                connection.execute("BEGIN")
                nodes = Nodes(connection)
                cache: dict[int, dict[str, str]] = {}
                for index in indexes:
                    worker = workers[index]
                    properties = _read_node(nodes, cache, worker.node_id)
                    parents = []
                    seen = {worker.node_id}
                    parent = properties.get("container_id", "")
                    while re.fullmatch(r"[1-9][0-9]{0,18}", parent):
                        node_id = int(parent)
                        if node_id in seen:
                            break
                        ancestor = _read_node(nodes, cache, node_id)
                        if ancestor.get("type") != "container":
                            break
                        parents.append(_title(node_id, ancestor, "Container"))
                        seen.add(node_id)
                        parent = ancestor.get("container_id", "")
                    entries[index] = SessionEntry(
                        worker, _title(worker.node_id, properties, "Node"), tuple(reversed(parents)),
                    )
        except (OSError, sqlite3.Error):
            # Keep all workers usable even if their workspace is unavailable.
            continue
    return tuple(entries)


def _read_node(nodes: Nodes, cache: dict[int, dict[str, str]], node_id: int) -> dict[str, str]:
    if node_id not in cache:
        try:
            cache[node_id] = nodes.get_all(node_id)
        except NodesError:
            cache[node_id] = {}
    return cache[node_id]


class SessionSwitcher(ModalScreen[None]):
    BINDINGS = [
        Binding("escape", "dismiss", show=False, priority=True),
        Binding("up", "previous", show=False, priority=True),
        Binding("down", "next", show=False, priority=True),
    ]

    DEFAULT_CSS = """
    SessionSwitcher { align: center middle; background: $background 55%; }
    #session-switcher {
        width: 76;
        max-width: 95%;
        height: auto;
        max-height: 90%;
        border: round $border;
        padding: 0 1;
        background: $surface;
    }
    #session-switcher-title { text-style: bold; }
    #session-options { height: auto; max-height: 12; }
    #session-message { height: auto; color: $text-muted; }
    #session-message.error { color: $error; }
    """

    def __init__(self, entries: Sequence[SessionEntry], error: str = "") -> None:
        super().__init__()
        self._entries = tuple((entry, entry.search_text) for entry in entries)
        self._discovery_error = error

    def compose(self) -> ComposeResult:
        with Vertical(id="session-switcher"):
            yield Static("Sessions", id="session-switcher-title")
            yield Input(placeholder="Search sessions", id="session-query", compact=True)
            yield OptionList(id="session-options", compact=True)
            yield Static(id="session-message", markup=False)

    def on_mount(self) -> None:
        self.query_one("#session-query", Input).focus()
        self._filter("")

    def _message(self, text: str, *, error: bool = False) -> None:
        message = self.query_one("#session-message", Static)
        message.update(text)
        message.set_class(error, "error")
        message.display = bool(text)

    def _filter(self, value: str) -> None:
        terms = value.casefold().split()
        matches = [
            Option(entry.render(), id=str(index))
            for index, (entry, text) in enumerate(self._entries)
            if all(term in text for term in terms)
        ]
        options = self.query_one(OptionList)
        options.clear_options().add_options(matches)
        options.display = bool(matches)
        options.highlighted = 0 if matches else None
        if self._discovery_error:
            self._message(self._discovery_error, error=True)
        elif not self._entries:
            self._message("No Sloon sessions")
        else:
            self._message("" if matches else "No matching sessions")

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self._filter(event.value)

    def action_previous(self) -> None:
        self.query_one(OptionList).action_cursor_up()

    def action_next(self) -> None:
        self.query_one(OptionList).action_cursor_down()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.query_one(OptionList).action_select()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        assert event.option_id is not None
        entry, _ = self._entries[int(event.option_id)]
        try:
            attach_worker(entry.worker)
        except (OSError, RuntimeError) as error:
            self._message(str(error), error=True)
        else:
            self.dismiss()
