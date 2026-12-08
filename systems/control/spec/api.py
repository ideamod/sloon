"""Public API contract for graph controls.

Terminal interaction contract:
- The workspace application hosts Control's bindings and sidebar. The
  sidebar starts hidden and Tab toggles it in normal navigation mode.
  Sidebar visibility is shared across tabs. The application handles tab
  commands and reserves 1 through 9 for switching tabs in normal mode.
  All bindings remain available while hidden. Command, search and
  property input use transient controls independently of the sidebar.
  Visibility changes never modify graph or Graph UI state. The application
  reserves ``s`` in normal mode for the session switcher. Typing ``s`` in
  a Control input continues to enter text. Ctrl+x inside the switcher
  targets its highlighted worker independently of Control selection.
- The exact command ``:kill`` invokes Sessions termination for the selected
  node in the current workspace, independent of node type. When execution
  delegates through a Container, the current delegate's worker is the
  fallback if the selected node has no worker of its own. With no selection
  it does nothing. Preserve the graph, node properties, selection, active
  container, and keyboard focus. Display failures through Control status.
- In normal mode, pressing ``t`` opens text input prefilled with the selected
  node's current title, or an empty value when it has no property set/title.
- The title input cursor starts immediately after the prefilled value.
- Submitting that input passes its exact text to ``set_selected_title``.
- While title input is open, typed keys are text and do not trigger normal-mode
  shortcuts.
- In normal mode, pressing ``c`` opens an empty input for a target node ID.
- Submitting a valid integer target attempts to connect the selected node to that
  target through ``connect``; invalid input does not modify the graph.
- Node dimensions use compact colon commands: ``:w<cells>`` and ``:h<rows>``
  with no whitespace between the command letter and decimal integer. Spaced
  forms such as ``:w 20`` and ``:h 2`` are invalid.
- ``:wc<cells>`` sets a custom width for the selected node's logical column
  in the active container and layout. ``:wc`` clears it. Use compact decimal
  syntax as for ``:w<cells>``. The global width command leaves custom widths
  intact. With no visible selection, column commands leave state unchanged.
- In normal navigation mode Alt+Left and Alt+Right decrease or increase the
  selected column's effective body width by one, bounded by the current
  layout's rendering minimum. With no visible selection, do nothing. Column
  commands and shortcuts persist immediately and preserve selection and
  logical placement. Unmodified arrows keep their existing behavior.
- ``:status <value>`` submits the value directly through
  ``set_selected_status``. The value must be one of ``none``, ``progress``,
  ``success``, ``warning``, or ``failure``. ``:status`` without a value and
  invalid values do not modify properties. No ``:s`` alias is provided.
- The exact command ``:tags`` opens a single-line input prefilled with the
  selected node's exact tags string, or an empty value when no property set is
  stored. Enter passes the exact input through ``set_selected_tags`` and Escape
  cancels without modifying the property set. While open, typed keys do not
  trigger normal-mode shortcuts.
- ``:layout mind-map`` and ``:layout free`` set the active container's layout,
  including at root. Missing or unsupported layout names leave state intact.
- In normal mode with ``mind-map`` active, Up Arrow increases the selected
  node's weight by one and Down Arrow decreases it by one. Left Arrow
  increases ``h_weight`` by one and Right Arrow decreases it by one. Use zero
  for missing or invalid weights. These operations keep selection on the
  same node and preserve the existing weight-based projection behavior.
- In normal mode with ``free`` active, Left and Right Arrow subtract or add
  one to ``free_x``, respectively. Up and Down Arrow subtract or add one to
  ``free_y``, respectively. The selected node stays selected. Arrow keys keep
  their input and search behavior while an input is open. The ``h``, ``j``,
  ``k``, and ``l`` keys navigate selection in the active layout through
  ``move`` and leave node coordinates intact.
- The exact command ``:weight`` opens a single-line input prefilled with the
  selected node's decimal weight. Enter stores a valid signed integer through
  ``set_selected_weight``; invalid input changes nothing. Escape cancels.
- The exact command ``:h_weight`` opens a single-line input prefilled with the
  selected node's decimal horizontal weight. Enter submits a signed integer
  through ``set_selected_h_weight``. Invalid input and Escape leave it unchanged.
- ``/`` opens live node selection. An all-decimal query retains direct node-ID
  navigation within the active graph. Any other non-blank query searches
  active graph titles by case-insensitive substring, including nodes hidden
  by collapse.
  Search results appear in a transient panel and show the
  query, match count, title, node ID, type, and status. Duplicate titles remain
  separate results in Graph node order. Up and Down change the active result,
  Enter selects it through ``select_node``, and Escape cancels without changing
  selection. Empty or whitespace-only queries never list every node.
- The terminal interface continuously displays a compact, read-only panel. Its
  first region is the latest Control status message, immediately above the
  selected-node information. Use restrained semantic styling for successful,
  warning, and error results.
- Selected-node information starts with ``SELECTED NODE`` and its ID, followed
  by a prominent title, then type and status. Style property set status as:
  ``none`` gray, ``progress`` blue, ``success`` green, ``warning`` yellow, and
  ``failure`` red.
- Display the current integer weight and horizontal weight with the selected-node
  metadata. Display param, note, and tags in separate, compact sections. Display all
  param and tags text.
  Display at most the first three note lines and append an ellipsis when more
  lines exist. This truncation is presentation-only and must not modify note
  data. Render empty title, param, note, and tags values unobtrusively.
- The panel scrolls when its content is longer than the viewport.
- Within the selected-node information, use one thin, dim horizontal rule after
  the header metadata, one between PARAM and NOTE, and one between NOTE and
  TAGS. Each rule spans the currently available content
  width, updates after terminal resize, and remains at least one cell wide in
  a narrow terminal. Do not render adjacent duplicate rules or add blank lines
  around them.
- When visible, refresh the panel after relevant Control operations and
  external workspace changes. Reading selected-node details is limited to
  the Graph UI selection ID and the corresponding node. Do not validate
  node visibility or change selection during the refresh.
  Selection and panel refreshes must not compute or display Agent Input.
  Preserve Unicode and multiline content. The layout must wrap and reflow at
  narrow widths and after terminal resize without fixed-width boxes.
- With no selection, display ``No node selected``. For a selected node without
  an property set, display empty title, param, note, and tags, effective type
  ``void``, and status ``none``. Displaying the panel must not modify data.
- The terminal interface does not support an ``:info`` command because Tab opens the selected-node sidebar.
- The exact command ``:note`` edits the selected node's note in Vim. Initialize
  a temporary UTF-8 file with the exact current note, suspend the terminal app,
  and run ``vim`` with that file. Always restore and refresh the app and remove
  the temporary file afterward.
- When Vim exits with status zero and the temporary file contents changed,
  decode them as UTF-8 and pass the exact text to ``set_selected_note``. Preserve
  Unicode, whitespace, newlines, and trailing newlines. An unchanged file
  (including ``:q!``), missing selection, launch/suspension/read failure, invalid
  UTF-8, or nonzero exit must not modify the property set and must be reported in
  the Control status message.
- The exact command ``:param`` uses the same temporary UTF-8 file, terminal
  suspension, Vim execution, unchanged-file handling, failure handling, cleanup,
  and refresh behavior as ``:note``, using the current parameter text and
  persisting changed contents through ``set_selected_param``. ``:param <value>``
  remains the direct inline parameter update command.
- The exact command ``:agent_input`` calls ``get_selected_agent_input`` on demand
  and opens the complete UTF-8 text in Vim using read-only mode.
  Use the same suspension, temporary-file cleanup, and refresh lifecycle as
  ``:note``. Discard all edits to the temporary file. Preserve selection, the
  active container, and graph data. Missing selection or unavailable input
  is reported in the status panel.
- In normal mode, ``y`` copies the selected node and ``Y`` also copies
  its outgoing-reachable nodes in the active graph. Both include the full
  contents of every copied container. ``p`` pastes the fragment with its
  root as an output of the selected node. In Control inputs these keys
  enter text. Native terminal paste remains a text editing action.
  Use Ctrl+C to quit from normal mode.
- In normal mode, ``g`` enters the selected container and ``q`` leaves the
  active container. Within an input these keys enter text. At root, ``q``
  has no effect.
- Selecting a node, navigating the graph, and entering or leaving a
  container leave any displayed interactive session in place. Explicit
  execution remains the action that can request a session.
- A ``:type`` command that would change a container to another type reports
  the rejection in the Control status panel.
- Copy and paste report the result in the Control status panel. Missing
  selection, invalid clipboard data, and clipboard I/O failures do not change
  the graph. Paste does not write to the clipboard.
- The command ``:color`` opens an input prefilled with the selected node's
  color. ``:color <value>`` sets it inline. Use ``none`` or submit an empty
  color input to restore the default.

Internal free layout coordinate initialization

``_initialize_free_coordinates`` initializes the immediate members of a
specified container. Use the container's decimal node ID as text, or the empty
string for root. Reject an invalid container ID with ValueError before writing
coordinates. Only edges between immediate members participate. Use the
complete Mind Map projection and logical layout, regardless of persisted
collapse state. Use global columns and add the preceding components' logical
row counts to each local row.

A node is already initialized if both ``free_x`` and ``free_y`` parse with
``int``. Reserve all such cells before assigning any coordinates and preserve
the original values verbatim, even when existing nodes share a cell. If either
property is missing or invalid, write both as integer strings. Process nodes
in Mind Map component order, then by column and row within each component.
Prefer the node's Mind Map cell. When occupied, search the integer grid by
increasing Manhattan distance, breaking ties by smaller row then smaller
column. Reserve each assigned cell before processing the next node.
For Free Layout navigation and movement, an incomplete pair has effective
coordinates ``(0, 0)``. This fallback does not initialize stored properties.
Explicit initialization for layout switching, creation, and paste continues
to use the placement rules above.

Read and write within one Nodes transaction. A failure propagates and rolls
back all coordinate writes. Empty containers and containers whose members
are all initialized require no writes. Preserve weights, connections,
container membership, selection, and expansion state.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Protocol

from systems.graph_ui.spec.api import GraphUIAPI
from systems.nodes import Nodes
from systems.node_types.spec.api import NodeType

NODE_COLORS = ("green", "red", "blue", "white", "gray", "orange", "yellow")


class Direction(Enum):
    LEFT = auto()
    RIGHT = auto()
    UP = auto()
    DOWN = auto()


@dataclass(frozen=True)
class NodeInfo:
    """Effective properties for an existing node.

    Control supplies its UI defaults for missing textual Nodes properties and
    parses ``weight`` and ``h_weight`` as integers, with zero for missing or
    invalid values.
    """

    node_id: int
    properties: dict[str, str | int]


@dataclass(frozen=True)
class TitleSearchResult:
    """Read-only property set metadata for one node-title match."""

    node_id: int
    title: str
    type: str
    status: str


class ControlAPI(Protocol):
    """Coordinate graph editing, selection, and node execution."""

    def enter_container(self) -> bool:
        """Enter the selected visible container, clear selection, and return True.

        A container is a node whose type property is exactly "container".
        Store its decimal node ID in the supplied Graph UI view. Empty
        containers are enterable. Return False with no changes when the
        selected node is absent, hidden, or has any other type.
        """
        ...

    def leave_container(self) -> bool:
        """Leave the active container and return True.

        Read the container's immediate parent from its container_id property,
        defaulting to root. Store that active ID in Graph UI and reveal and select
        the exited container in the parent graph. For an invalid active ID
        or ancestry, set the view to root and clear selection.
        At root return False without changes. There is no navigation stack.
        """
        ...

    def select_node(self, node_id: int) -> bool:
        """Reveal and select an existing node in the active graph.

        First call :meth:`reveal_node`. If revealing succeeds, select the node
        through Graph UI and return True.

        If ``node_id`` is invalid, missing, or outside the active graph, return
        False without changing collapse state or selection. Propagate graph
        validation errors without changing selection.
        """
        ...

    def reveal_node(self, node_id: int) -> bool:
        """Expand only the collapsed nodes needed to reveal ``node_id``.

        Return False without modifying state when ``node_id`` is not an
        integer (excluding bool) or is outside the active graph. Return True
        without modifying state when it is already visible.

        Project active graph membership and read collapsed state, then
        ask Mind Map Projection for the collapsed display-tree ancestors before
        changing persistence. Expand only IDs in that plan using
        ``GraphUIAPI.set_node_collapsed(id,
        False)``. Preserve unrelated collapsed nodes.

        Do not change selection, graph topology, node properties, dimensions,
        or other Graph UI state. Propagate graph validation errors; validation
        failures occur before any collapse state is changed.
        """
        ...

    def get_selected_info(self) -> NodeInfo | None:
        """Return effective properties for the node identified by Graph UI selection.

        Read the selection ID and the corresponding node's properties directly.
        Return None for an absent or invalid selection or a missing node.
        Do not validate visibility, project the graph, modify state, or invoke
        Node Type behavior.
        """
        ...

    def get_selected_agent_input(self) -> str | None:
        """Compute Agent Input for the selected existing node on demand.

        Raise NodeNotFoundError if no existing graph node is selected.
        Resolve the selected node's type and call its get_agent_input with
        the node ID, workspace path, and Nodes API. Recompute on each call.
        Return None if type resolution or computation fails or the result
        is not a string. An empty string is a valid result.
        Do not modify graph data, execute the node, or render it.
        """
        ...

    def search_titles(self, query: str) -> tuple[TitleSearchResult, ...]:
        """Return deterministic case-insensitive partial title matches.

        ``query`` must be a string. Raise ``ValueError`` for any other value.
        Strip leading and trailing query whitespace, then compare with
        ``str.casefold``. Return an empty tuple for an empty or whitespace-only
        query rather than matching every node.

        Search all workspace nodes in Graph order, including those in nested
        containers and those hidden by collapse. Read properties only through
        ``Nodes``. Nodes without properties, properties with an
        empty title, and nodes deleted before their property set can be read are
        skipped. Preserve duplicate titles as distinct results.

        Each result contains the title exactly as stored plus its node ID,
        property set type, and status. Do not modify Graph, Graph UI, collapse or
        selection state, Nodes, or node execution state.
        """
        ...

    def select_search_result(self, node_id: int) -> bool:
        """Reveal and select a title search result anywhere in the workspace.

        Look up the node's current immediate container through Nodes. Switch
        to that container, or to root when the membership is missing or empty.
        Use Mind Map Projection to expand the target's collapsed ancestors in
        the destination graph. Preserve all unrelated collapse state. Persist
        the active container and selection through Graph UI so Visualization
        can display and scroll to the result.

        Return False without changing state for an invalid ID, missing node,
        or invalid container ancestry. Plan the reveal before updating Graph
        UI. Leave stored graph data intact.
        """
        ...

    def get_active_layout(self) -> str:
        """Return the Graph UI layout for the effective active container.

        Use the root graph when the active container ID or ancestry is invalid.
        Defaults and persistence follow the Graph UI contract.
        """
        ...

    def set_active_layout(self, layout_id: str) -> None:
        """Set the effective active container's layout to ``mind-map`` or ``free``.

        For ``free``, initialize coordinates before persisting the layout in
        Graph UI. Both steps share one Nodes transaction. An initialization
        or persistence failure propagates and rolls back both steps. An
        unsupported layout raises ValueError. Preserve selection, expansion,
        weights, and valid coordinate pairs. Switching to ``mind-map`` keeps
        all stored coordinates as they are.
        """
        ...

    def move_selected_free(self, direction: Direction) -> int | None:
        """Move the selected immediate member one cell in the free layout.

        Return None without changes if the active layout is ``mind-map`` or
        there is no selected immediate member. If either coordinate is missing
        or invalid, move from effective coordinates ``(0, 0)`` and persist
        both resulting coordinates as integer strings.
        Allow any integer cell, including occupied and negative cells.
        Only the selected node's coordinates may change.

        Movement uses one Nodes transaction. A failure propagates and rolls
        back all coordinate writes. Return the moved
        node's ID and preserve selection, expansion, weights, connections,
        and container membership.
        """
        ...

    def move(self, direction: Direction) -> int | None:
        """Move selection in the requested direction in the active layout.

        In ``mind-map`` mode, recalculate Mind Map Projection from the current
        graph and collapse state, then calculate Mind Map Logical Layout from
        the visible projection. If no visible graph node is selected, select
        the first display root.

        In ``free`` mode, read the immediate members' current ``free_x`` and
        ``free_y`` values. Include every immediate member, using ``(0, 0)``
        if either value is missing or fails Python's ``int()`` conversion.
        Include all nodes sharing a cell. Right and
        Down select the next higher node ID in the current cell when one
        exists. Left and Up select the next lower ID. Continue spatial
        navigation when there is no such ID. Ignore connections and expansion
        state. For spatial navigation, prefer the
        nearest node on the same row for Left and Right or on the same column
        for Up and Down. Otherwise choose the nearest node in the strict
        directional half-plane by Manhattan distance. Break equal distances
        by ascending node ID. If the stored selection is absent from the
        active container, select its lowest immediate member ID.

        Keep and return the current visible selection if there is no candidate
        in that direction. Return None without changing stored selection if
        nothing is displayed. The only persisted change is to Graph UI
        selection when the selected node changes.
        """
        ...

    def create_node(self) -> int:
        """Create and select a disconnected graph node.

        Return its ID.

        Store the effective active container ID as container_id for all nodes
        created through Control. At root, omit the property. Membership is
        assigned at creation and is unavailable for editing through Control.
        An invalid active ID or ancestry uses root for graph operations.
        Do not materialize other standard defaults unnecessarily.
        """
        ...

    def create_output(self) -> int | None:
        """Create a node connected from the selected node.

        Create an edge:
            selected -> new

        In Free Layout, the selected node must be an immediate member of the
        active container. Initialize any incomplete coordinate pairs with
        the existing initializer before placement. Place the new node one
        column to the right of the selected node. Prefer the selected row
        ``y``, then search that column in order ``y + 1``, ``y - 1``,
        ``y + 2``, ``y - 2``, and so on. Reserve cells occupied by all
        immediate members and preserve their valid coordinates. Persist
        initialization, the new node, its coordinates, and the connection
        in one Nodes transaction. Select and return the new node without
        changing expansion state.

        In Mind Map, reveal, select, and return the new node.

        If no existing node is selected, return None
        without changing anything.
        """
        ...

    def create_input(self) -> int | None:
        """Create a node connected to the selected node.

        Create an edge:
            new -> selected

        Apply the same placement rules, transaction, and selection behavior
        as :meth:`create_output`. In Free Layout use the column one to the
        left of the selected node.

        If no existing node is selected, return None
        without changing anything.
        """
        ...

    def delete_selected(self) -> int | None:
        """Delete the selected graph node.

        Return the deleted node ID.

        Connected edges are removed by Graph.

        Before deletion, read the selected node's inputs in the active graph
        in Graph order. After deletion, select the first surviving input when
        one exists. If an ordinary node has no input, do not make another
        selection.

        For a container, delete all its immediate members and descend through
        nested containers in one Nodes transaction. Visit each node at most
        once. Follow only exact membership references to containers. Clear
        selection if no input survives. Do not repair malformed properties.

        If no existing node is selected, return None
        without changing anything.

        Copy-chain reproperty set is not part of this contract.
        """
        ...

    def connect(self, target_id: int) -> bool:
        """Connect the selected node to target_id.

        Create:
            selected -> target

        Return True if both nodes belong to the active graph and the connection
        preserves a directed acyclic graph.

        Reject self-loops and cycles.

        Invalid operations must not modify the graph.
        """
        ...

    def disconnect(self, other_id: int) -> bool:
        """Remove edges between the selected node and other_id.

        Remove edges in either direction.

        Return True if both distinct nodes exist.
        Missing edges are accepted.

        Otherwise return False without changing the graph.
        """
        ...

    def disconnect_all(self) -> int | None:
        """Remove all incoming and outgoing edges of the selected node.

        Return the number of removed edges.

        Return None without changes if there is no
        existing selected node.
        """
        ...

    def set_node_width(self, width: int) -> bool:
        """Set the global node width.

        Accept only integers >= 3, excluding bool.

        Persist through GraphUIAPI.

        Return True on success, False for invalid input.
        Invalid input must not change the current width.
        """
        ...

    def set_selected_column_width(self, width: int | None) -> bool:
        """Persist a width of at least 3, or clear the selected column with None.

        Return False for invalid widths or when there is no visible selection.
        Use the active root or container and layout. Preserve navigation and
        node properties.
        """
        ...

    def adjust_selected_column_width(self, delta: int) -> int | None:
        """Adjust the effective width by delta and return the resulting width.

        Use the selected column's override or the workspace default and
        respect the rendering minimum. Leave settings intact when already
        at the minimum and asked to shrink. Return None with no selection.
        """
        ...

    def set_node_height(self, height: int) -> bool:
        """Set the global number of interior node text rows.

        Accept only integers >= 1, excluding bool.

        Persist through GraphUIAPI.

        Return True on success, False for invalid input.
        Invalid input must not change the current height.
        """
        ...

    def toggle_node_ids(self) -> bool:
        """Toggle global node-ID visibility and return the new value.

        Read and persist the setting through ``GraphUIAPI``. Do not modify the
        graph, node properties, selection, or node dimensions.

        This operation implements the argument-free ``:id`` command.
        """
        ...

    def toggle_selected_collapse(self) -> bool | None:
        """Toggle collapse state for the selected visible non-leaf node.

        Persist the new state through ``GraphUIAPI`` and keep selection on the
        toggled node. Return True when newly collapsed and False when newly
        expanded. Return None without changes when there is no selected
        visible node or the selected node has no display-tree children.

        Do not modify Graph nodes or edges, node properties, selection, node
        dimensions, or collapsed state belonging to any other node.
        """
        ...

    def set_selected_type(self, type: str) -> bool:
        """Change the selected node's application ``type`` property.

        Require a non-empty string.
        Persist only this property; preserve every other stored property.
        Missing application properties retain their effective Control defaults
        without being materialized in Nodes.

        Do not require the type to be registered in Node Types.

        Return False without changes if:
        - no existing node is selected;
        - type is not a string;
        - type is empty;
        - the selected node is a container and the requested type is different.

        Any ordinary node can become a container. Reapplying the current
        container type is accepted. Other property edits keep their usual
        behavior. Persist successful type assignments through Nodes and
        return True.
        """
        ...

    def set_selected_param(self, param: str) -> bool:
        """Change the selected node's application ``param`` property.

        Require a string, including an empty string.

        Persist only this property and preserve every other stored property.

        Preserve whitespace, punctuation, and case exactly.

        Return False without changes if:
        - no existing node is selected;
        - param is not a string.

        Otherwise persist and return True.
        """
        ...

    def set_selected_color(self, color: str) -> bool:
        """Set the selected node's color, or clear it with an empty string.

        Return False if the color is invalid or no existing node is selected.
        """
        ...

    def set_selected_title(self, title: str) -> bool:
        """Change the selected node's application ``title`` property.

        Require a string, including an empty string.

        Persist only this property and preserve every other stored property.

        Preserve whitespace, punctuation, and case exactly.

        Return False without changes if:
        - no existing node is selected;
        - title is not a string.

        Otherwise persist and return True.
        """
        ...

    def set_selected_status(self, status: str) -> bool:
        """Change the selected node's application ``status`` property.

        Accept exactly one of: ``none``, ``progress``, ``success``,
        ``warning``, or ``failure``.

        Persist only this property and preserve every other stored property.

        Return False without changes if there is no existing selected node or
        status is not one of the allowed strings. Otherwise persist through
        Nodes and return True.
        """
        ...

    def set_selected_note(self, note: str) -> bool:
        """Change the selected node's application ``note`` property.

        Require a string, including an empty string. Preserve the exact value,
        including Unicode text, whitespace, and line breaks, without trimming
        or normalization.

        Persist only this property and preserve every other stored property.

        Return False without changes if there is no existing selected node or
        note is not a string. Otherwise persist through Nodes and
        return True. Do not modify Graph UI.
        """
        ...

    def set_selected_tags(self, tags: str) -> bool:
        """Change the selected node's application ``tags`` property.

        Require a string, including an empty string. Preserve the exact value,
        including Unicode, whitespace, commas, and repeated tag names, without
        parsing, trimming, normalization, per-tag validation, or deduplication.

        Persist only this property and preserve every other stored property.

        Return False without changes if there is no existing selected node or
        tags is not a string. Otherwise persist through Nodes and
        return True. Do not modify Graph UI.
        """
        ...

    def set_selected_weight(self, weight: int) -> bool:
        """Change the selected node's application ``weight`` property.

        Accept integers, excluding bool, including positive, negative, and
        zero. Store its decimal text representation through Nodes and preserve
        every other stored property.

        Return False without changes for an invalid value or when no existing
        node is selected. Otherwise persist through Nodes, keep the
        same selection, and return True.
        """
        ...

    def set_selected_h_weight(self, h_weight: int) -> bool:
        """Change the selected node's horizontal weight.

        Accept signed integers, excluding bool. Store nonzero values as decimal
        text through Nodes. For zero, remove the optional property so its
        default applies. Preserve the selected node and other properties. If
        the new projection hides the selection, expand only its collapsed
        display-tree ancestors.
        Return False for an invalid value or absent visible selection.
        """
        ...

    def copy_selected(self, *, include_outputs: bool = False) -> str | None:
        """Serialize a graph fragment rooted at the selected node.

        Return None for absent or stale selection, or when an outgoing copy
        starts outside the active graph. With include_outputs, follow outgoing
        edges within the selected node's graph. For each included container,
        collect all immediate members, even disconnected ones, and descend
        into nested containers. Visit each node once, including in cyclic data.
        Keep all edges between included nodes of the same graph. Read only
        Nodes topology and container membership to decide what to include.
        Collapse and visibility are irrelevant. Copy changes no stored state.

        The JSON object has exactly five fields. ``format`` is
        ``"sloon-graph-fragment"``, ``version`` is the integer 1, and
        ``root`` is the original positive integer ID of the selected node.
        ``nodes`` is an array of objects with exactly ``id`` and
        ``properties`` fields. Each properties object contains every stored
        property, including original containment text, using non-empty string
        keys and string values. Empty properties are valid. ``edges`` is an
        array of two-element integer arrays [source, target] in original IDs.
        The payload carries no workspace identity or UI state. The terminal
        interface writes the returned text to the system clipboard.
        """
        ...

    def paste_selected(self, clipboard_text: str) -> int | None:
        """Paste a fragment as a new output of the selected node.

        Allocate fresh IDs, restore the fragment edges using those IDs, and
        connect the selected node to the new root in one Nodes transaction.
        The root's source membership identifies the top-level graph. Assign
        its members to the active graph, omitting container_id at root.
        Remap other membership IDs to newly created containers. Preserve
        properties verbatim, including param and arbitrary text references,
        except for top-level free coordinates as described below. Return the
        new root ID and preserve selection and UI state.

        In Free Layout, initialize any incomplete coordinate pairs among the
        destination's existing immediate members before creating the fragment.
        For one top-level node, use output-node placement and replace its
        copied coordinates. For multiple top-level nodes, keep their relative
        positions if their coordinate pairs are valid and unique. Otherwise
        derive relative positions from the fully expanded Mind Map layout of
        the fragment's top-level nodes and the edges between them.

        Translate all top-level nodes together so the root is one column to
        the right of the selected node. Try the selected node's row, then root
        row offsets ``+1``, ``-1``, ``+2``, ``-2``, and so on until every
        translated cell is free of existing immediate members. Preserve the
        valid positions of existing members and the original coordinates of
        copied descendants. Commit initialization, placement, membership,
        and connections together in the paste transaction.

        Return None for invalid clipboard text or when no existing node in the
        active graph is selected. Reject unknown formats and versions,
        duplicate keys, node IDs or edges, dangling references, containment
        outside the fragment below the top level, cross-graph edges, and
        cycles in edges or containment. The top-level graph may reference
        its original parent outside the fragment. Nodes validates admissible
        property keys and values. Nodes validation failures roll back and
        return None. Other storage failures roll back and propagate.

        Each paste is independent of prior pastes and of the source workspace.
        The terminal interface reads the clipboard and leaves its contents intact.
        """
        ...

    def execute_selected(self) -> bool:
        """Execute the currently selected existing node.

        Return False if no existing graph node is selected.

        Otherwise:
        1. Read the selected node's stored type, using "void" when absent.
        2. Resolve its Node Type.
        3. Build NodeContext with the selected node ID, the absolute workspace
           path, the Nodes API, and the caller's optional tab-opening
           capability. The Node Type reads any required properties through
           Nodes.
        4. Call NodeType.execute(context).
        5. Return True if execute returns normally.

        If ``type`` is missing, resolve as type "void" without persisting it.

        Propagate exceptions raised during execution.

        Control delegates execution without inspecting the node type for
        interactive behavior. A node may request presentation through
        Sessions as part of its execution. Control does not manage panes,
        tmux clients, or keyboard focus outside its own terminal UI.

        Do not change selection automatically.
        """
        ...

    def kill_selected(self) -> None:
        """Terminate the selected node's worker through Sessions, if selected.

        Use the current selection ID and workspace path. Obtain any delegated
        execution target from Node Types. Leave graph and UI state intact and
        propagate Sessions errors to the caller.
        """
        ...


def open_control(
    nodes: Nodes,
    graph_ui: GraphUIAPI,
    resolve_node_type: Callable[[str], NodeType],
    *,
    workspace_path: Path,
    open_workspace_tab: Callable[[Path], None] | None = None,
) -> ControlAPI:
    """Open graph controls over existing system APIs.

    Dependencies:
        Graph UI:
            Active container ID, per-container layout, selection, global node
            dimensions, and collapsed node IDs.

        Nodes:
            Graph structure and mutations, including stored node properties
            and Free Layout coordinates.

        Node Type resolver:
            Resolve and execute node behavior through the public
            ``resolve_node_type`` interface.

    The caller supplies the absolute path of the workspace backing Nodes.
    Control passes it to every node execution context. When supplied,
    ``open_workspace_tab`` is available only in the execution context.
    Standalone callers can omit it.

    Control does not own the dependencies or their connections.

    Mind Map directional movement uses the visible graph from Mind Map
    Projection and recalculates Mind Map Logical Layout. Free Layout
    directional movement uses the coordinates of the active container's
    immediate members.

    Control does not render nodes, calculate physical
    geometry, or route edges.
    """
    ...
