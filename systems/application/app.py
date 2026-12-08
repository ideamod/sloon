"""Compose workspace tabs and controls in a single Textual app."""

from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
import sqlite3

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, HorizontalScroll, Vertical
from textual.geometry import Region
from textual.widgets import Static

from systems.control import open_control
from systems.control.app import ControlApp
from systems.control.spec.api import ControlAPI
from systems.graph_ui import open_graph_ui, open_graph_view
from systems.graph_ui.spec.api import GraphUIAPI
from systems.nodes import Nodes, NodesError
from systems.node_types import resolve_node_type
from systems.sessions import application_interface
from systems.storage import Storage, workspace_path
from systems.visualization import open_visualization
from systems.visualization.spec.api import VisualizationAPI

from .session_switcher import SessionSwitcher


_MAX_TABS = 9
_DatabaseRevision = tuple[int, int]
_ViewRevision = tuple[_DatabaseRevision, tuple[str, int | None]]


@dataclass(eq=False)
class _Workspace:
    path: Path
    nodes: Nodes
    graph_ui: GraphUIAPI
    connection: sqlite3.Connection
    storage: Storage | None = None
    label_revision: _DatabaseRevision | None = None

    def read_revision(self) -> _DatabaseRevision:
        external, = self.connection.execute("PRAGMA data_version").fetchone()
        return external, self.connection.total_changes

    def close(self) -> None:
        if self.storage is not None:
            self.storage.close()


@dataclass
class _Tab:
    workspace: _Workspace
    graph_ui: GraphUIAPI
    scroll_position: tuple[float, float] | None = None
    container_title: str = ""

    @property
    def navigation(self) -> tuple[str, int | None]:
        return self.graph_ui.get_active_container_id(), self.graph_ui.get_selected_node()


def _open_tab(workspace: _Workspace, source: _Tab | None = None) -> _Tab:
    navigation = workspace.graph_ui if source is None else source.graph_ui
    graph_ui = open_graph_view(
        workspace.connection,
        active_container_id=navigation.get_active_container_id(),
        selected_node=navigation.get_selected_node(),
    )
    return _Tab(workspace, graph_ui)


def _open_visualization(tab: _Tab) -> VisualizationAPI:
    return open_visualization(
        tab.workspace.nodes, tab.graph_ui, resolve_node_type, workspace_path=tab.workspace.path,
    )


class SloonApp(ControlApp):
    BINDINGS = [
        Binding("tab", "toggle_sidebar", "Toggle sidebar", show=False, priority=True),
        Binding("s", "switch_session", "Switch session", show=False, priority=True),
        *(
            Binding(str(position), f"switch_tab({position - 1})", show=False, priority=True)
            for position in range(1, _MAX_TABS + 1)
        ),
    ]

    CSS = ControlApp.CSS + """
    Screen { overflow: hidden; }
    #tab-bar {
        height: 1;
        background: $surface;
        color: $text-muted;
        scrollbar-size: 0 0;
    }
    #tab-labels { height: 1; width: auto; }
    #workspace-area { height: 1fr; }
    #control-sidebar {
        display: none;
        width: 36%;
        max-width: 46;
        height: 100%;
        background: $background;
    }
    #search-results-scroll { height: auto; max-height: 35%; }
    """

    def __init__(
        self, nodes: Nodes, graph_ui: GraphUIAPI, workspace_path: Path,
        connection: sqlite3.Connection,
    ) -> None:
        workspace = _Workspace(workspace_path.resolve(), nodes, graph_ui, connection)
        tab = _open_tab(workspace)
        super().__init__(self._open_control(tab))
        self._workspaces = {workspace.path: workspace}
        self._tabs = [tab]
        self._active_index = 0
        self._revision = self._read_revision(tab)
        self._graph = _open_visualization(tab).create_viewport(reveal_on_resize=False)
        self._active_label = Region(0, 0, 1, 1)

    @property
    def _active_tab(self) -> _Tab:
        return self._tabs[self._active_index]

    def _open_control(self, tab: _Tab) -> ControlAPI:
        return open_control(
            tab.workspace.nodes, tab.graph_ui, resolve_node_type,
            workspace_path=tab.workspace.path, open_workspace_tab=self._new_tab,
        )

    def compose(self) -> ComposeResult:
        with HorizontalScroll(id="tab-bar", can_focus=False, can_focus_children=False):
            yield Static(id="tab-labels")
        with Horizontal(id="workspace-area"):
            yield self._graph
            with Vertical(id="control-sidebar"):
                yield from self.compose_details()
        yield self.search_panel()
        yield self.command_input()

    def on_mount(self) -> None:
        self.screen.styles.background = self._graph.background_color
        self._update_tab_titles(self._active_tab.workspace, self._revision[0])
        self._render_tab_bar()
        self.set_interval(0.1, self._refresh_workspace)

    def on_unmount(self) -> None:
        for workspace in self._workspaces.values():
            workspace.close()

    def on_resize(self) -> None:
        self.call_after_refresh(self._refresh_selected_node_info)
        self.call_after_refresh(self._scroll_to_active_label)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if self.screen.is_modal:
            return False
        if action in {"toggle_sidebar", "switch_session", "switch_tab"}:
            return self._input_mode is None
        return super().check_action(action, parameters)

    def action_toggle_sidebar(self) -> None:
        sidebar = self.query_one("#control-sidebar", Vertical)
        position = self._graph.scroll_position
        sidebar.display = not sidebar.display
        self._graph.restore_scroll_position(position)
        if sidebar.display:
            self.call_after_refresh(self._refresh_selected_node_info)

    async def action_switch_session(self) -> None:
        await self.push_screen(
            SessionSwitcher(tuple(self._workspaces)), self._session_switcher_closed,
        )

    def _session_switcher_closed(self, _result: None) -> None:
        self._refresh_workspace()
        self.call_after_refresh(self._refresh_selected_node_info)
        self.call_after_refresh(self._scroll_to_active_label)

    def action_switch_tab(self, index: int) -> None:
        if index == self._active_index or index >= len(self._tabs):
            return
        tab = self._tabs[index]
        try:
            revision = self._read_revision(tab)
            visualization = _open_visualization(tab)
        except (ValueError, sqlite3.Error) as error:
            self._show_status(f"Could not switch tab: {error}")
            return
        self._activate_tab(index, visualization, revision)

    def _run_command(self, value: str) -> None:
        parts = value.split(maxsplit=1)
        command = parts[0] if parts else ""
        argument = parts[1].strip() if len(parts) == 2 else ""
        if command == "tabnew":
            try:
                self._new_tab(Path(argument) if argument else None)
            except (ValueError, OSError, RuntimeError, NodesError, sqlite3.Error) as error:
                self._show_status(f"Could not open tab: {error}")
        elif command == "tabclose" and not argument:
            self._close_tab()
        else:
            super()._run_command(value)

    def _new_tab(self, path: Path | None = None) -> None:
        if len(self._tabs) >= _MAX_TABS:
            raise ValueError(f"Cannot open more than {_MAX_TABS} tabs")

        active = self._active_tab
        with ExitStack() as cleanup:
            workspace = active.workspace
            if path is not None:
                path = workspace_path(path.expanduser())
                resolved = path.resolve()
                workspace = self._workspaces.get(resolved)
                if workspace is None:
                    storage = Storage.open(path)
                    cleanup.callback(storage.close)
                    connection = storage.connection()
                    workspace = _Workspace(
                        resolved, Nodes(connection), open_graph_ui(connection), connection, storage,
                    )
            tab = _open_tab(workspace, source=active if path is None else None)
            if path is None:
                tab.scroll_position = self._graph.scroll_position
            revision = self._read_revision(tab)
            visualization = _open_visualization(tab)
            self._workspaces[workspace.path] = workspace
            self._tabs.append(tab)
            cleanup.pop_all()
        self._activate_tab(len(self._tabs) - 1, visualization, revision)

    def _close_tab(self) -> None:
        if len(self._tabs) == 1:
            return
        index = self._active_index
        closed = self._active_tab
        successor = index + 1 if index + 1 < len(self._tabs) else index - 1
        self.action_switch_tab(successor)
        if self._active_tab is closed:
            return
        self._tabs.pop(index)
        if successor > index:
            self._active_index -= 1
        if all(tab.workspace is not closed.workspace for tab in self._tabs):
            del self._workspaces[closed.workspace.path]
            closed.workspace.close()
        self._render_tab_bar()

    def _activate_tab(
        self, index: int, visualization: VisualizationAPI, revision: _ViewRevision,
    ) -> None:
        self._active_tab.scroll_position = self._graph.scroll_position
        self._active_index = index
        tab = self._active_tab
        self._control = self._open_control(tab)
        visualization.create_viewport(
            viewport=self._graph, scroll_position=tab.scroll_position, reveal_on_resize=False,
        )
        self._revision = revision
        self._update_tab_titles(tab.workspace, revision[0])
        self._render_tab_bar()
        self._refresh_selected_node_info()

    def _update_tab_titles(self, workspace: _Workspace, revision: _DatabaseRevision) -> None:
        workspace.label_revision = revision
        for tab in self._tabs:
            if tab.workspace is not workspace:
                continue
            container_id = tab.graph_ui.get_active_container_id()
            tab.container_title = ""
            if not container_id:
                continue
            try:
                node_id = int(container_id)
                if str(node_id) != container_id:
                    continue
                properties = workspace.nodes.get_many([node_id], ["type", "title"])[node_id]
            except (NodesError, ValueError, sqlite3.Error):
                continue
            if properties.get("type") == "container":
                title = " ".join(properties.get("title", "").split())
                tab.container_title = title or f"#{node_id}"

    def _refresh_inactive_tab_titles(self, active: _Workspace) -> bool:
        workspaces = {
            tab.workspace for tab in self._tabs
            if tab.workspace is not active and tab.graph_ui.get_active_container_id()
        }
        changed = False
        for workspace in workspaces:
            try:
                revision = workspace.read_revision()
            except sqlite3.OperationalError:
                continue
            if revision != workspace.label_revision:
                self._update_tab_titles(workspace, revision)
                changed = True
        return changed

    def _render_tab_bar(self) -> None:
        labels = Text(no_wrap=True, end="")
        for index, tab in enumerate(self._tabs):
            workspace_name = " ".join(tab.workspace.path.name.split())
            label = f" {index + 1} {workspace_name}"
            if tab.container_title:
                label += f" / {tab.container_title}"
            active = index == self._active_index
            position = labels.cell_len if active else 0
            labels.append(f"{label} ", style="reverse bold" if active else None)
            if active:
                self._active_label = Region(position, 0, labels.cell_len - position, 1)
        widget = self.query_one("#tab-labels", Static)
        if labels != widget.content:
            widget.update(labels)
            self.call_after_refresh(self._scroll_to_active_label)

    def _scroll_to_active_label(self) -> None:
        if not self.screen_stack or self.screen.is_modal:
            return
        bar = self.query_one("#tab-bar", HorizontalScroll)
        label = self._active_label
        region = Region(label.x, 0, min(label.width, max(1, bar.size.width)), 1)
        bar.scroll_to_region(region, animate=False, force=True, immediate=True)

    def _show_search_panel(self) -> None:
        self.query_one("#search-results-scroll").display = True

    def _refresh_selected_node_info(self, *, width: int | None = None) -> None:
        if not self.screen_stack or self.screen.is_modal:
            return
        sidebar = self.query_one("#control-sidebar", Vertical)
        if sidebar.display:
            super()._refresh_selected_node_info(width=sidebar.size.width)

    @staticmethod
    def _read_revision(tab: _Tab) -> _ViewRevision:
        return tab.workspace.read_revision(), tab.navigation

    def _refresh_workspace(self) -> None:
        if not self.screen_stack or self.screen.is_modal:
            return
        tab = self._active_tab
        titles_changed = self._refresh_inactive_tab_titles(tab.workspace)
        try:
            revision = self._read_revision(tab)
        except sqlite3.OperationalError:
            revision = self._revision
        if revision != self._revision:
            database_revision, navigation = revision
            old_database_revision, old_navigation = self._revision
            if self._graph.refresh_graph(reveal_selection=navigation != old_navigation):
                self._revision = revision
            if database_revision != old_database_revision or navigation[0] != old_navigation[0]:
                self._update_tab_titles(tab.workspace, database_revision)
                titles_changed = True
            self._refresh_selected_node_info()
            if self._input_mode == "select":
                self._update_search(self._search_query)
        if titles_changed:
            self._render_tab_bar()

    def _on_control_status(self, status: str, severity: str) -> None:
        self._refresh_workspace()
        if not self.query_one("#control-sidebar").display and not status.startswith("Selected: "):
            self.notify(status, severity="information" if severity == "success" else severity)


def main(nodes: Nodes, graph_ui: GraphUIAPI, workspace_path: Path,
         connection: sqlite3.Connection) -> None:
    app = SloonApp(nodes, graph_ui, workspace_path, connection)
    with application_interface():
        app.run()
