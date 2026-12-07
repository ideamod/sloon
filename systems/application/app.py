"""Compose the workspace graph and controls in a single Textual app."""

from pathlib import Path
import sqlite3

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical

from systems.control import open_control
from systems.control.app import ControlApp
from systems.graph_ui.spec.api import GraphUIAPI
from systems.nodes import Nodes
from systems.node_types import resolve_node_type
from systems.sessions import application_interface, list_workers
from systems.visualization import open_visualization

from .session_switcher import SessionSwitcher, resolve_entries


class SloonApp(ControlApp):
    BINDINGS = [
        Binding("tab", "toggle_sidebar", "Toggle sidebar", show=False, priority=True),
        Binding("s", "switch_session", "Switch session", show=False),
    ]

    CSS = ControlApp.CSS + """
    Screen { overflow: hidden; }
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
        super().__init__(open_control(nodes, graph_ui, resolve_node_type, workspace_path=workspace_path))
        self._connection = connection
        self._workspace_path = workspace_path
        self._revision = self._read_revision()
        self._graph = open_visualization(
            nodes, graph_ui, resolve_node_type, workspace_path=workspace_path,
        ).create_viewport()

    def compose(self) -> ComposeResult:
        with Horizontal(id="workspace-area"):
            yield self._graph
            with Vertical(id="control-sidebar"):
                yield from self.compose_details()
        yield self.search_panel()
        yield self.command_input()

    def on_mount(self) -> None:
        self.screen.styles.background = self._graph.background_color
        self.set_interval(0.1, self._refresh_workspace)

    def on_resize(self) -> None:
        self.call_after_refresh(self._refresh_selected_node_info)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if self.screen.is_modal:
            return False
        if action in {"toggle_sidebar", "switch_session"}:
            return self._input_mode is None
        return super().check_action(action, parameters)

    def action_toggle_sidebar(self) -> None:
        sidebar = self.query_one("#control-sidebar", Vertical)
        sidebar.display = not sidebar.display
        if sidebar.display:
            self.call_after_refresh(self._refresh_selected_node_info)

    def action_switch_session(self) -> None:
        try:
            workers = list_workers(known_workspaces=(self._workspace_path,))
        except (OSError, RuntimeError) as error:
            switcher = SessionSwitcher((), f"Could not list sessions: {error}")
        else:
            switcher = SessionSwitcher(resolve_entries(workers))
        self.push_screen(switcher, self._session_switcher_closed)

    def _session_switcher_closed(self, _result: None) -> None:
        self._refresh_workspace()
        self.call_after_refresh(self._refresh_selected_node_info)

    def _show_search_panel(self) -> None:
        self.query_one("#search-results-scroll").display = True

    def _refresh_selected_node_info(self, *, width: int | None = None) -> None:
        if self.screen.is_modal:
            return
        sidebar = self.query_one("#control-sidebar", Vertical)
        if sidebar.display:
            super()._refresh_selected_node_info(width=sidebar.size.width)

    def _read_revision(self) -> tuple[int, int]:
        external, = self._connection.execute("PRAGMA data_version").fetchone()
        return external, self._connection.total_changes

    def _refresh_workspace(self) -> None:
        if self.screen.is_modal:
            return
        try:
            revision = self._read_revision()
        except sqlite3.OperationalError:
            return
        if revision != self._revision:
            if self._graph.refresh_graph():
                self._revision = revision
            self._refresh_selected_node_info()
            if self._input_mode == "select":
                self._update_search(self._search_query)

    def _on_control_status(self, status: str, severity: str) -> None:
        self._refresh_workspace()
        if not self.query_one("#control-sidebar").display and not status.startswith("Selected: "):
            self.notify(status, severity="information" if severity == "success" else severity)


def main(nodes: Nodes, graph_ui: GraphUIAPI, workspace_path: Path,
         connection: sqlite3.Connection) -> None:
    app = SloonApp(nodes, graph_ui, workspace_path, connection)
    with application_interface():
        app.run()
