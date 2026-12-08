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
from systems.sessions import Worker, attach_worker, kill_worker, list_workers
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
        Binding("escape", "escape", show=False, priority=True),
        Binding("k", "previous", show=False),
        Binding("j", "next", show=False),
        Binding("up", "previous", show=False, priority=True),
        Binding("down", "next", show=False, priority=True),
        Binding("slash", "search", show=False, priority=True),
        Binding("enter", "open_worker", show=False, priority=True),
        Binding("ctrl+x", "kill_worker", "Kill", show=False, priority=True),
    ]

    NORMAL_HINTS = "j/k ↑/↓ Select  / Search  Enter Open  Ctrl+x Kill  Esc Close"
    SEARCH_HINTS = "Enter Apply  Esc Cancel"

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
    #session-query, #session-filter { display: none; }
    #session-options { height: auto; max-height: 12; }
    #session-filter, #session-message, #session-hints { height: auto; color: $text-muted; }
    #session-message.error { color: $error; }
    """

    def __init__(self, workspace_paths: tuple[Path, ...]) -> None:
        super().__init__()
        self._workspace_paths = workspace_paths
        self._entries: dict[str, tuple[SessionEntry, str]] = {}
        self._next_option_id = 0
        self._discovery_error = ""
        self._search_origin: tuple[str, str | None] | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="session-switcher"):
            yield Static("Sessions", id="session-switcher-title")
            yield Static(id="session-filter", markup=False)
            yield Input(placeholder="Search sessions", id="session-query", compact=True,
                        select_on_focus=False, disabled=True)
            yield OptionList(id="session-options", compact=True)
            yield Static(id="session-message", markup=False)
            yield Static(self.NORMAL_HINTS, id="session-hints")

    def on_mount(self) -> None:
        self._refresh_inventory()

    def _refresh_inventory(self, index: int = 0) -> None:
        try:
            workers = list_workers(known_workspaces=self._workspace_paths)
            entries = resolve_entries(workers)
        except (OSError, RuntimeError) as error:
            self._discovery_error = f"Could not list sessions: {error}"
        else:
            # Queued selection events from the previous inventory keep
            # their old option IDs and can't target a different worker.
            self._entries = {
                str(option_id): (entry, entry.search_text)
                for option_id, entry in enumerate(entries, self._next_option_id)
            }
            self._next_option_id += len(entries)
            self._discovery_error = ""
        self._filter(self.query_one(Input).value, index)

    def _message(self, text: str, *, error: bool = False) -> None:
        message = self.query_one("#session-message", Static)
        message.update(text)
        message.set_class(error, "error")
        message.display = bool(text)

    def _filter(self, value: str, index: int | None = None, fallback_id: str | None = None) -> None:
        options = self.query_one(OptionList)
        selected = options.highlighted_option
        if index is None:
            index = options.highlighted or 0
        terms = value.casefold().split()
        matches = [
            Option(entry.render(), id=option_id)
            for option_id, (entry, text) in self._entries.items()
            if all(term in text for term in terms)
        ]
        options.clear_options().add_options(matches)
        options.display = bool(matches)
        if matches:
            indexes = {option.id: index for index, option in enumerate(matches)}
            nearest = indexes.get(fallback_id, min(index, len(matches) - 1))
            options.highlighted = indexes.get(selected.id, nearest) if selected else nearest
        if self._search_origin is None:
            active_filter = self.query_one("#session-filter", Static)
            active_filter.update(f"/{value}")
            active_filter.display = bool(terms)
            self.set_focus(options if matches else None)
        if self._discovery_error:
            self._message(self._discovery_error, error=True)
        elif not self._entries:
            self._message("No Sloon sessions")
        else:
            self._message("" if matches else "No matching sessions")

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in {"search", "open_worker", "kill_worker"}:
            return self._search_origin is None
        return super().check_action(action, parameters)

    def action_search(self) -> None:
        query = self.query_one(Input)
        options = self.query_one(OptionList)
        selected = options.highlighted_option
        self._search_origin = query.value, selected.id if selected else None
        options.can_focus = False
        self.query_one("#session-filter").display = False
        self.query_one("#session-hints", Static).update(self.SEARCH_HINTS)
        query.disabled = False
        query.display = True
        self.set_focus(query)
        query.cursor_position = len(query.value)

    def action_escape(self) -> None:
        if self._search_origin is None:
            self.dismiss()
        else:
            query, option_id = self._search_origin
            self._finish_search(query, option_id)

    def _finish_search(self, value: str, fallback_id: str | None = None) -> None:
        self._search_origin = None
        query = self.query_one(Input)
        query.value = value
        query.display = False
        query.disabled = True
        self.query_one(OptionList).can_focus = True
        self.query_one("#session-hints", Static).update(self.NORMAL_HINTS)
        self._filter(value, fallback_id=fallback_id)

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        if self._search_origin is not None:
            self._filter(event.input.value)

    def action_previous(self) -> None:
        self.query_one(OptionList).action_cursor_up()

    def action_next(self) -> None:
        self.query_one(OptionList).action_cursor_down()

    def action_kill_worker(self) -> None:
        options = self.query_one(OptionList)
        index = options.highlighted
        if index is None:
            return
        option_id = options.get_option_at_index(index).id
        assert option_id is not None
        entry, _ = self._entries[option_id]
        try:
            kill_worker(entry.worker)
        except (OSError, RuntimeError) as error:
            self._message(str(error), error=True)
        else:
            del self._entries[option_id]
            self._refresh_inventory(index)

    def action_open_worker(self) -> None:
        self.query_one(OptionList).action_select()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if self._search_origin is not None:
            self._finish_search(event.value)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if self._search_origin is not None:
            return
        selected = self._entries.get(event.option_id) if event.option_id is not None else None
        if selected is None:
            return
        entry, _ = selected
        try:
            attach_worker(entry.worker)
        except (OSError, RuntimeError) as error:
            self._message(str(error), error=True)
        else:
            self.dismiss()
