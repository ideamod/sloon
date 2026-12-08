"""Public contract for terminal graph visualization.

Visualization supplies a read-only, embeddable Textual graph viewport. Graph UI supplies the selected
layout for the effective active container, including the root graph. A missing
or invalid container ancestry uses the same root fallback as Mind Map mode.
The viewer supports Mind Map and Free Logical Layout.
Visualization reads workspace state through the supplied interfaces. A
workspace without a layout settings table uses Mind Map without changing its
schema.
"""

from pathlib import Path
from typing import Callable, Protocol

from textual.containers import ScrollableContainer

from systems.geometry.spec.api import GeometryAPI
from systems.geometry.spec.schema import Size
from systems.graph_ui.spec.api import GraphUIAPI
from systems.mind_map.logical_layout.spec.api import MindMapLogicalLayoutAPI
from systems.nodes import Nodes
from systems.node_types.spec.api import NodeType


class GraphViewport(ScrollableContainer):
    """Graph widget owned by Visualization and mounted by the application."""

    @property
    def background_color(self) -> str:
        """Return the configured canvas background."""
        ...

    @property
    def scroll_position(self) -> tuple[float, float]:
        """Return the scroll origin, including a saved origin clipped by the viewport."""
        ...

    def restore_scroll_position(self, position: tuple[float, float]) -> None:
        """Restore the given origin after layout, constrained to scroll bounds.

        Retain a clipped origin until the viewport is scrolled elsewhere.
        """
        ...

    def refresh_graph(self, *, reveal_selection: bool = True) -> bool:
        """Read current dependencies and display a new snapshot when changed.

        Return false and keep the last valid snapshot if a refresh fails.
        The host decides when updates are needed. Resizing the widget only
        changes the visible region of the existing snapshot. When
        ``reveal_selection`` is false, refreshing preserves the scroll origin
        within the new canvas bounds.
        """
        ...


class VisualizationAPI(Protocol):
    """A terminal viewer over application-owned graph interfaces.

    Colors come from ``config/theme.yaml`` in the Visualization system
    directory. The file is loaded once when the viewer opens, regardless of
    working directory. It is a flat mapping of the documented semantic color
    keys to ``#RRGGBB`` values. The configured background fills the entire
    terminal screen and viewport, including empty space outside graph content,
    with empty, small, or oversized graphs and after terminal resizing or
    collapse changes. Selection retains its explicit configured background.
    Missing required keys, unknown keys, duplicate keys, or malformed
    entries raise ``ValueError`` naming the offending key. The loaded theme
    remains fixed for the viewer lifetime.

    Keys: background-color, text-color-normal, text-color-selected,
    selection-color, border-color-normal, border-color-selected, edge-color,
    status-icon-color-none, status-icon-color-progress,
    status-icon-color-success, status-icon-color-warning, and
    status-icon-color-failure. Background color applies to the screen, viewport,
    and canvas; selected
    node cells use selection-color. Node borders use the optional
    node-color-green, node-color-red, node-color-blue, node-color-white,
    node-color-gray, node-color-orange, or node-color-yellow entry matching
    their stored color property. Selected nodes use the corresponding
    ``-selected`` variant, such as node-color-green-selected. A missing color
    or theme entry falls back to border-color-normal or border-color-selected
    according to selection. Node text uses its normal or selected foreground.
    Edges use edge-color. Status squares use
    their status foreground even when selected, with selection-color behind
    them. Colors do not alter glyphs, geometry, or navigation.

    Free Layout uses the same canvas, text, edge, and status foregrounds.
    Its borderless bodies use ``free-node-color-default`` and
    ``free-selection-color``, with optional ``free-node-color-<color>`` and
    ``free-node-color-<color>-selected`` backgrounds for the existing node
    colors. Missing compact default and selection keys fall back to the
    canvas and standard selection colors, respectively.

    The viewer retains the interfaces supplied to :func:`open_visualization`,
    but does not own, close, or modify them. Unless documented otherwise,
    methods are intended to be called from the same application/UI thread;
    thread-safe refresh is not part of this contract.
    """

    def create_viewport(
        self, *, viewport: GraphViewport | None = None,
        scroll_position: tuple[float, float] | None = None,
        reveal_on_resize: bool = True,
    ) -> GraphViewport:
        """Show the current snapshot in a new or already mounted viewport.

        Reusing a viewport replaces its snapshot and future refresh source.
        Restore the given scroll position after layout, constrained to the
        new bounds. With no saved origin, start at the canvas origin and
        reveal the selection. Disable ``reveal_on_resize`` to keep the current
        origin on resize where the bounds allow it.
        """
        ...

    def run(self) -> None:
        """Launch the Textual viewer and block until it exits.

        In Mind Map, every displayed node is rendered as a bordered main rectangle. When Graph
        UI's global ID-visibility setting is enabled, the rectangle is followed
        by one reserved row for its plain decimal ID. For each node, the viewer
        gets its property set from the retained ``Nodes``. It
        resolves the property set's type and calls ``NodeType.render()`` with a
        ``NodeContext`` containing the visible node ID, the absolute workspace
        path, and the Nodes API. The renderer reads any properties it needs
        through Nodes. The same Visualization property
        interpretation applies at startup (including initial layout), explicit
        refresh, and polling. Every property map permitted by Nodes is accepted
        for Visualization's own interpretation. Defaults and fallbacks apply
        independently per visible node and are never written to Nodes.

        - ``title``: UTF-8 text is displayed literally with the existing
          wrapping and truncation. CRLF, CR, and LF become spaces before
          wrapping. Other C0 and C1 control characters and DEL are omitted
          from display text. An absent title, empty title, or title made empty
          by omitting controls uses ``NodeRender.title``, with the same text
          handling. ``NodeRender.override_title`` gives the render title
          precedence. If the final title is empty, the interior is blank.
        - ``weight``: Text accepted by Python's ``int()``, including its
          configured conversion limit, is used by Mind Map Projection for neighbor
          ordering and, for roots, component ordering. Absent or unconvertible
          text uses zero.
        - ``h_weight``: Mind Map Projection root selection uses this optional signed
          integer text. Absent or unconvertible text uses zero.
        - ``color``: Exact lowercase ``green``, ``red``, ``blue``,
          ``white``, ``gray``, ``orange``, and ``yellow`` select themed
          border colors in Mind Map and body backgrounds in Free Layout.
          An absent or unsupported value, or a missing corresponding theme
          entry, uses the default for the current layout and selection state.
        - ``status``: Exact lowercase ``none``, ``progress``, ``success``,
          ``warning``, and ``failure`` select the corresponding status
          indicator color. An absent or unsupported value uses ``none``.
        - ``type``: Exact, case-sensitive identifiers select discovered Node
          Types renderers. An absent value uses ``void``. Unrecognized text,
          including empty text, resolves to Void through the Node Types
          resolver. Renderer and resolver failures continue to follow the
          dependency failure contract.

        Visualization ignores other keys, including ``param``, ``note``,
        and ``tags``. Built-in Copy interprets its own ``param`` through Nodes
        and can return an inherited title. Built-in External Node reads its
        own param and the container's direct neighbors to supply its title
        and border style.
        Visualization never calls ``NodeType.execute()`` and neither
        Visualization nor a conforming ``render()`` call modifies Graph or
        Nodes.

        The main rectangle contains the property set title using Visualization's
        existing wrapping and truncation behavior. When that title is absent
        or empty after removing unsupported controls,
        it uses ``NodeRender.title`` instead, allowing a copy node to inherit
        the title supplied by the node it copies. When
        ``NodeRender.override_title`` is true, the renderer title is used in
        all cases. In Mind Map, ``NodeRender.border_style`` selects the
        border. The top-left border junction is replaced by the single-cell square
        ``■`` for solid, dashed, and double borders. Its foreground color is determined by the
        property set status through the corresponding ``status-icon-color-*``
        theme key. The default values are gray, blue, green, yellow, and red
        for ``none``, ``progress``, ``success``, ``warning``, and ``failure``.
        Selection styling applies the same selection background to the square
        as to the rest of the node while its foreground remains determined
        exclusively by status. Selecting or deselecting a node does not
        modify its status. The square occupies the existing corner cell for
        those border styles, preserving node and envelope dimensions.
        Assignment notes, tags, and weights are not displayed inside node
        rectangles. Visualization leaves interpretation of notes and tags to
        node types.
        The supported styles and exact terminal translations are::

            solid:  horizontal ``─`` and vertical ``│``
            dashed: horizontal ``╌`` and vertical ``╎``
            double: horizontal ``═`` and vertical ``║``
            tilde: ``~`` on top and bottom, ``│`` on the sides, normal border color
            tilde_error: the same glyphs in bold red

        Solid and dashed borders use the corner glyphs ``┌``, ``┐``, ``└``,
        and ``┘``. Double borders use ``╔``, ``╗``, ``╚``, and ``╝``.
        The tilde styles use square corners ``┌``, ``┐``, ``└``, and ``┘``
        with the same color and boldness as the rest of the border. The
        upper-left corner stays visible in the status square's usual cell.
        Separator junctions use ``~``.
        The error style overrides custom and selected border foreground colors.
        Selection backgrounds, dimensions, and edge placement follow the same
        rules for every style. An unsupported border style or invalid ``NodeRender``
        raises ``ValueError`` during opening or explicit refresh. Polling
        retains the last valid snapshot. Any node type can choose any style.

        A visible endpoint marked by Mind Map Projection for an omitted connection
        has a red lowercase ``o`` at every border cell, including corners
        and separator junctions. This takes precedence over the usual border
        color, border style, and corner status square. Tilde styles retain
        their own border glyphs even for omitted endpoints. Selection background,
        text, and occupied size follow the usual rules.

        The visible main rectangle is exactly ``node_width`` terminal cells
        wide and ``node_height + 2`` rows high: one top border, exactly
        ``node_height`` interior text rows, and one bottom border. In this
        rendering description, ``node_width`` is the effective body width of
        the node's logical column. Use the exact active container and layout's
        custom width where present and the workspace default elsewhere. All
        nodes in a column use the same width regardless of title length.

        A visible collapsed node displays an internal indicator only when it
        has at least one display-tree child. The indicator
        occupies the rightmost three columns of the existing main rectangle.
        A style-matched vertical separator precedes two indicator-content
        cells, containing ``+`` centered as ``"+ "``. The top separator is
        ``┬`` and the bottom separator is ``┴`` for solid and dashed borders.
        For ``node_width=12`` the solid structure is::

            ■───────┬──┐
            │ title │+ │
            └───────┴──┘

        A dashed collapsed node uses the same junction characters with dashed
        horizontal and vertical segments::

            ■╌╌╌╌╌╌╌┬╌╌┐
            ╎ title ╎+ ╎
            └╌╌╌╌╌╌╌┴╌╌┘

        A double collapsed node uses double junctions ``╦`` and ``╩``::

            ■═══════╦══╗
            ║ title ║+ ║
            ╚═══════╩══╝

        Its external width and height are unchanged. Expanded nodes and
        collapsed leaves use the ordinary rectangle without a separator. A
        collapsed indicator requires ``node_width >= 6`` so at least one title
        cell remains. A custom width is raised to six for the entire column
        while it includes an indicator. A smaller workspace default without
        an override remains invalid for a column with an indicator. Opening or
        explicit refresh raises ``ValueError``, and polling keeps the last
        valid snapshot.

        Title text is rendered literally; Rich markup has no special
        meaning. Before wrapping, every explicit line-break sequence is
        replaced with one space. Text is then greedily wrapped across the
        ``node_width - 2`` interior terminal cells for an ordinary node, or
        ``node_width - 5`` title cells for a collapsed node with an indicator,
        and exactly ``node_height`` rows. A line uses the greatest prefix that fits,
        preferring the last available whitespace boundary; whitespace used as
        the wrap boundary is not rendered at either edge. A word that cannot
        fit on an otherwise empty line is split at the available width. If all
        normalized text fits, no ellipsis is added and any unused interior rows
        are blank. If normalized text remains after the final available row,
        that row ends with the single-cell, single-character ellipsis ``…``:
        append it when space remains, or replace the final visible cell with it
        when the row is full. Thus a one-cell interior renders only ``…`` when
        truncation is required. An empty title leaves every interior row
        blank.

        When ID visibility is enabled in Mind Map, the node ID is rendered independently
        of property set, node type, and title content. It is the complete
        untruncated decimal form
        of the ID, including a minus sign for a negative ID. It has no border
        and no background rectangle. It occupies the row immediately below
        the main rectangle and is right-aligned with the main rectangle: the
        ID's final character is directly below the main rectangle's right
        border. The selected-node styling covers both the main rectangle and
        the plain ID, so selection remains visible in both regions. When ID
        visibility is disabled, no ID or ID row is rendered and selection
        styling covers only the visible main rectangle.

        Each rectangle supplied by Geometry is the complete occupied envelope
        reserved for a node, not merely the visible main rectangle. For an
        envelope ``rect``, main width ``node_width``, main height
        ``node_height + 2``, and ID text ``str(node_id)``, the exact top-left
        coordinates are::

            main_x = rect.x + rect.width - node_width
            main_y = rect.y
            id_x = rect.x + rect.width - len(str(node_id))
            id_y = rect.y + node_height + 2

        With IDs enabled, the occupied envelope is ``node_height + 3`` rows high. Its width is
        shared within each column and is large enough for both that column's
        main rectangle and every complete visible ID. Consequently, an ID wider than the main rectangle
        extends to its left while retaining the common right edge, entirely
        within the envelope. Geometry places only these envelopes; it has no
        responsibility for title wrapping, main-rectangle layout, or ID
        layout. Visualization introduces no separate text-layout or ID-layout
        subsystem. With IDs disabled, the occupied envelope is exactly
        ``node_width`` cells wide and ``node_height + 2`` rows high. It is the
        visible main rectangle itself, and ID length has no effect on geometry.

        In ``mind-map`` mode, render the retained visible connections supplied
        by Mind Map Projection. Use a shared line in the column gap for siblings with overlapping
        connection ranges. Place a directional arrow on each child's branch,
        pointing left or right according to the original stored direction.
        Edges run at the height of the main rectangles and stop at occupied
        envelope boundaries. The complete occupied envelope takes visual precedence:
        edge cells that would overlap it are clipped or omitted, so an edge can
        never obscure a main rectangle or ID.

        The content area is scrollable horizontally and vertically when the
        geometry exceeds the terminal viewport. Empty graphs launch as a
        usable empty viewer.

        In ``mind-map`` mode, Visualization reads complete nodes and
        edges from Nodes, along with type, membership, `weight`, and `h_weight` properties, and
        reads collapsed IDs and the active container ID from Graph UI. It
        passes these inputs to Mind Map Projection. The returned graph supplies
        the ordered visible forest for Mind Map Logical Layout and the visible edges
        and omission marks for rendering. Geometry converts the layout to
        physical rectangles.
        Visualization reads titles for the returned nodes. Mind Map Projection
        owns visibility traversal. A collapsed indicator can raise the
        effective width of a custom column to its six-cell minimum. Node
        height and ID row reservation remain independent of expansion state.

        In ``free`` mode, scope the graph to the immediate members of the
        active container. Read their ``free_x`` and ``free_y`` properties and
        parse them with Python's ``int()``. If either value is absent or
        cannot be converted, use ``(0, 0)`` for that node without writing it
        to Nodes. Pass the effective coordinates of every immediate member
        to Free Logical Layout for normalized logical positions. At a shared cell,
        display the selected occupant if present or the lowest-ID occupant
        otherwise. Use a bright red body background in either selection state
        and use contrasting glyphs. Bold and underlined body text indicate
        selection on red. A cell with one occupant uses the normal palette.
        Expansion state, Mind Map projection,
        and omitted-connection warnings have no display role in this mode.

        Free Layout renders a borderless body of ``max(node_width, 8)``
        columns and ``node_height`` rows. The minimum applies only to compact
        display. Reserve one separator row in the canvas background whether
        IDs are shown or hidden. An enabled ID is right-aligned in that row
        and uses the selected or normal text styling. The shared envelope
        width in each column fits its body and every immediate member's
        complete ID, including occupants hidden behind another node. Look up
        overrides by the original signed free_x coordinate. Use one envelope
        per logical cell, including empty cells, with four terminal columns
        between adjacent envelopes. Sum the widths of earlier columns when
        placing each normalized column, including custom widths of empty
        columns within the displayed span.

        On the first body row, place the type symbol at offset 1 and the
        title at offset 3. Align every wrapped title row at the same offset,
        with a title field eight columns narrower than the body. Preserve
        the remaining cells as horizontal padding and indicator positions.
        Use the resolved type's built-in symbol where known and ``·`` for
        other types. Blend the symbol foreground 12 percent toward the
        current node background. Translate the existing ``tilde_error``
        border style into a white ``×`` on red at five cells from the right
        edge. The next cell displays the independent status glyph ``◌``,
        ``✓``, ``!``, or ``×`` for progress, success, warning, or failure.
        There are no tree expansion glyphs. Title precedence and the Node
        Types contract remain the same as in Mind Map.

        Add two columns of canvas background on each horizontal side and
        one row above and below the Free Layout content, including routed
        edges. Keep this padding outside the occupied node envelopes.
        Read coordinates without initializing, repairing, or persisting them.

        Route all directed connections whose endpoints are displayed through
        Free Layout Edge Routing, using the actual visible body rectangles
        for the four side-center ports and body obstacles. Separator rows,
        extra ID width, and canvas margins do not contribute to port geometry.
        Reserve the cells where IDs can appear as separate obstacles, even
        when IDs are hidden, so the separator stays in place and changing ID
        visibility can reuse routes. Render orthogonal lines, rounded corners,
        junctions, and crossings in the configured edge color. Place an arrow
        pointing toward the target in the last free cell before its boundary.
        The final cell touches the target body at its port without replacing
        node content. Skip unroutable connections. When opposing arrows share
        a cell, use ``↔`` or ``↕`` to show both. For other arrow conflicts,
        use the axis of the first connection in node-ID order. The canvas
        includes any exterior line cells, using a
        viewport offset when needed. Node rectangles and their relative
        positions remain fixed, and scrolling accounts for the canvas offset.

        While running, the viewer polls its retained graph, graph-UI, and node
        property set dependencies every 100 milliseconds.
        Changes to the active layout or free coordinates update placement
        through the same refresh mechanism. Selecting another occupant of a
        shared cell updates the displayed node and its connections. Selection changes
        are redrawn using the current placement and
        automatically scrolled into view. When collapse expansion reveals a
        newly selected node, its visible projection and placement are updated
        before its complete envelope is scrolled into view. Graph topology changes trigger fresh
        logical layout, size, and geometry calculations before being redrawn;
        a topology change can also change the widest ID and shared occupied
        width. Updates that change the visible forest recalculate placement.
        Hidden nested-state changes with no display effect reuse placement. A node-width, node-height, or
        ID-visibility change triggers fresh wrapping, sizes, and geometry.
        Assignment changes trigger fresh type resolution, presentation,
        status-indicator and border rendering, and title wrapping;
        because title content does not affect the fixed node dimensions, those
        changes alone do not require new geometry. If the selected node moves, its complete occupied
        envelope is scrolled into view again. If any polled state is
        temporarily invalid or cannot produce a display snapshot, the last
        valid snapshot remains displayed and polling continues.

        The method returns normally when the viewer exits. Textual startup or
        runtime failures are not converted to visualization-specific exception
        types. Calling ``run`` again after the viewer has exited is not
        guaranteed to be supported.
        """
        ...

    def refresh(
        self,
        logical_layout: MindMapLogicalLayoutAPI | None = None,
        geometry: GeometryAPI | None = None,
    ) -> None:
        """Replace the displayed snapshot after an external state change.

        On every call, the viewer rereads the current layout from ``GraphUIAPI``
        and reads the relevant graph, presentation, and UI inputs for that
        layout. It resolves each displayed node type and calls ``NodeType.render()`` for
        its border style. It never calls
        ``NodeType.execute()``. Text is rewrapped using the title precedence
        rules described in :meth:`VisualizationAPI.run` on every
        successful refresh, including after width, height, or property set
        changes.

        With no arguments, when remaining in ``mind-map`` mode, the complete graph's nodes and edges must be
        unchanged from the graph snapshot associated with the accepted
        placement. If graph
        topology has changed, ``ValueError`` is raised rather than silently
        displaying it with stale logical placement. Otherwise the viewer
        recalculates placement as needed when the active graph, collapse state,
        or node weights change the visible forest. It redraws omission marks,
        selection, border style, status indicator, collapsed-node indicator,
        and title text. Geometry is recalculated when the forest, default or
        custom column widths, node height, or ID visibility changes. Changes
        in width leave the logical layout and selection intact. Title changes alone leave the
        fixed occupied size unchanged.

        In ``free`` mode, the viewer calculates placement from current
        membership and coordinates. Recalculate routes when displayed body
        or ID obstacle bounds or connections between displayed nodes change. Reuse routes
        across idle refreshes and selection or presentation changes that leave
        those inputs intact. Toggling IDs in Free Layout only changes the
        separator-row text. A layout switch recalculates placement
        for the new mode unless the caller supplies Mind Map placement for
        the newly selected ``mind-map`` mode.

        In ``mind-map`` mode, when both ``logical_layout`` and ``geometry`` are supplied, the viewer
        accepts them as updated placement for the graph state read by this
        call, rereads all graph-UI and property set state, and schedules the
        display to be redrawn. Supplying only one of the two placement
        arguments raises ``ValueError``. A complete placement pair is ignored
        in ``free`` mode. The method does not mutate any supplied system.

        Newly supplied layout and geometry must each contain exactly the nodes
        currently returned by Mind Map Projection. Every geometry rectangle
        represents one node's complete occupied envelope and must have the exact
        dimensions returned for that node by :func:`measure_node_sizes` using
        the same property set state and current graph-UI width and
        height and ID visibility. Any dependency, argument, topology, or placement validation
        failure raises ``ValueError`` and preserves the complete last
        successfully accepted display snapshot, including its selection,
        title text, wrapping, and dimensions.

        A selected ID that is ``None`` or is absent from the visible graph is
        valid: no node is highlighted, and the stored selection is left
        unchanged. When the ID exists, its main rectangle and, when visible,
        external ID must remain visually distinct from those of unselected nodes.

        When remaining in Mind Map mode after complete graph topology changes,
        supply recalculated placement to explicit ``refresh``. Collapse-only
        changes are recalculated by a no-argument refresh. ``refresh`` may be called before
        :meth:`run`; a successful call updates the snapshot that the viewer
        will display when launched.
        """
        ...


def measure_node_sizes(
    node_ids: list[int],
    nodes: Nodes,
    node_type_resolver: Callable[[str], NodeType],
    node_width: int = 12,
    node_height: int = 1,
    show_node_ids: bool = True,
) -> dict[int, Size]:
    """Return the exact Mind Map occupied-envelope size for each node.

    This is the visualization system's sizing step, not a placement, text-
    wrapping, or layout calculation. The result contains one ``Size`` for
    every supplied node ID and is suitable for the ``sizes`` argument of
    ``geometry.calculate_geometry``. To preserve display-snapshot validation,
    the function gets each property set and validates its string fields. Title
    content and collapse state do not affect the returned size. The retained
    node-type resolver, ``display``, and ``command`` are never called, and
    neither dependency is modified.

    ``node_width``, defaulting to 12 terminal cells, is the visible main
    rectangle's width. ``node_height``, defaulting to 1, is the exact number of
    its interior text rows. The shared occupied width is::

        max(node_width, max(len(str(node_id)) for node_id in node_ids))

    With ``show_node_ids=True``, every returned ``Size`` uses that shared width and a height of
    ``node_height + 3``: ``node_height + 2`` rows for the bordered main
    rectangle and one additional row for the plain external ID. All node sizes
    are therefore identical within a snapshot. No border or background space
    is added to the ID width, and neither empty nor overflowing title text
    changes the size. With ``show_node_ids=False``, every size is exactly
    ``Size(node_width, node_height + 2)``. No ID row is reserved and even an ID
    wider than ``node_width`` does not increase the occupied width.

    When these sizes are passed to ``geometry.calculate_geometry``, that
    call's ``node_width`` must be the shared occupied width returned here,
    rather than the visible main-rectangle width supplied to this function.
    This is needed because Geometry validates per-node widths but uses its
    global ``node_width`` argument for every output rectangle. For a non-empty
    result, the shared value can be read from any returned ``Size.width``.
    Geometry remains responsible only for placing the occupied envelopes and
    remains unaware of the main rectangle, wrapped text, and external ID.

    ``node_width`` must be an integer of at least 3, ``node_height`` must be an
    integer of at least 1, and ``show_node_ids`` must be a bool. ``node_ids``
    is normally the visible-node snapshot returned by Mind Map Projection and must
    contain unique integers.
    ``ValueError`` is raised for duplicate IDs, invalid dimensions, or a
    property result that is not a dictionary of text keys and values.
    Dependency lookup errors otherwise propagate. The existing
    geometry ``Size`` is returned directly. For an empty ``node_ids`` list,
    the result is empty and no shared occupied width is needed. Mind Map Logical Layout
    and Geometry receive only these sizes and remain independent of property set
    titles, node types, and the meaning of the reserved external-ID row.
    """
    ...


def open_visualization(
    nodes: Nodes,
    graph_ui: GraphUIAPI,
    node_type_resolver: Callable[[str], NodeType],
    logical_layout: MindMapLogicalLayoutAPI | None = None,
    geometry: GeometryAPI | None = None,
    *,
    workspace_path: Path,
) -> VisualizationAPI:
    """Create a viewer over existing graph, display, and placement APIs.

    The caller supplies the absolute path of the workspace backing Nodes.
    The viewer passes it to every render context, including during refresh.

    Opening reads the active layout, calculates the display state for that
    mode, resolves displayed node types, and calls ``NodeType.render()``.
    The optional Mind Map layout and geometry are supplied together. Opening
    uses them in ``mind-map`` mode or calculates placement when they are
    absent. In ``free`` mode, it calculates placement from stored coordinates.
    The property set title is the primary
    source of text inside each node unless ``NodeRender.override_title`` is
    true. Missing or empty titles use the fallback described in
    :meth:`VisualizationAPI.run`. ``NodeRender.border_style``
    supplies the border style. The viewer retains the supplied dependencies
    for refresh, but creates no persistence, opens no SQLite connection, and takes
    ownership of none of them.

    Supplied Mind Map placement must contain exactly the nodes currently
    returned by Mind Map Projection. Geometry rectangles are occupied envelopes
    rather than main-node rectangles, and their dimensions must match
    :func:`measure_node_sizes` for those node IDs using the supplied property set
    API and current graph-UI width, height, and ID visibility. A mismatch or a
    property result that is not a dictionary of text keys and values raises
    ``ValueError`` and no viewer is returned.
    An empty visible graph, empty layout, and empty geometry form a valid
    initial snapshot and require no visible node presentation lookups.

    A caller using ``geometry.calculate_geometry`` must configure that call
    with the shared occupied width returned by :func:`measure_node_sizes`, not
    the graph-UI width that controls the visible main rectangle. Visualization
    derives the right-aligned main rectangle, wrapped text, and plain ID from
    each accepted occupied envelope. Geometry remains unaware of all three.

    If later dependency reads or placement calculations fail, polling retains the
    last successful snapshot.

    This factory only constructs the public viewer. Application startup,
    dependency construction, error reporting, and the intended ``make show``
    entry point remain outside the visualization contract.
    """
    ...
