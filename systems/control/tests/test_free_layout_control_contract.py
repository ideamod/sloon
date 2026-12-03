"""Contract tests for layout commands and movement in the active container."""

import asyncio
from contextlib import closing
import sqlite3

import pytest
from textual.widgets import Input, Static

from systems.control import Direction, open_control
from systems.control.app import ControlApp
from systems.graph_ui import open_graph_ui
from systems.node_types import resolve_node_type
from systems.nodes import Nodes


@pytest.fixture
def graph(tmp_path):
    with closing(sqlite3.connect(tmp_path / "workspace.db")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        nodes = Nodes(connection)
        ui = open_graph_ui(connection)
        control = open_control(nodes, ui, resolve_node_type, workspace_path=tmp_path)
        yield nodes, ui, control


def _coordinates(nodes, node_id):
    return nodes.get(node_id, "free_x"), nodes.get(node_id, "free_y")


def test_layout_commands_and_arrow_bindings(graph):
    nodes, ui, control = graph
    selected = nodes.create_node(title="Selected", weight="2", h_weight="3")
    ui.select_node(selected)
    ui.set_node_collapsed(selected, True)

    async def exercise():
        app = ControlApp(control)
        async with app.run_test() as pilot:
            await pilot.press(":", *"layout free", "enter")
            assert ui.get_container_layout("") == "free"
            assert _coordinates(nodes, selected) == ("0", "0")
            for key, expected in (
                ("left", ("-1", "0")), ("up", ("-1", "-1")),
                ("right", ("0", "-1")), ("down", ("0", "0")),
            ):
                await pilot.press(key)
                assert _coordinates(nodes, selected) == expected
                assert ui.get_selected_node() == selected
            assert nodes.get(selected, "weight") == "2"
            assert nodes.get(selected, "h_weight") == "3"

            await pilot.press("t", "left", "up")
            title = app.query_one("#node-command", Input)
            assert title.cursor_position == len("Selected") - 1
            assert _coordinates(nodes, selected) == ("0", "0")
            await pilot.press("escape")

            await pilot.press(":", *"layout invalid", "enter")
            assert app.query_one("#status", Static).render().plain.startswith("Invalid layout")
            assert ui.get_container_layout("") == "free"
            await pilot.press(":", *"layout mind-map", "enter")
            assert ui.get_container_layout("") == "mind-map"

            await pilot.press("up", "left")
            assert nodes.get(selected, "weight") == "3"
            assert nodes.get(selected, "h_weight") == "4"
            await pilot.press("down", "right")
            assert nodes.get(selected, "weight") == "2"
            assert nodes.get(selected, "h_weight") == "3"
            assert _coordinates(nodes, selected) == ("0", "0")
            assert ui.get_selected_node() == selected
            assert ui.get_collapsed_node_ids() == {selected}

    asyncio.run(exercise())


def test_layout_switches_are_independent_and_preserve_existing_coordinates(graph):
    nodes, ui, control = graph
    outer = nodes.create_node(type="container", free_x=" -4 ", free_y="+05")
    inner = nodes.create_node(type="container", container_id=str(outer))
    member = nodes.create_node(container_id=str(inner))

    control.set_active_layout("free")
    assert _coordinates(nodes, outer) == (" -4 ", "+05")
    assert "free_x" not in nodes.get_all(inner)

    ui.set_active_container_id(str(outer))
    assert control.get_active_layout() == "mind-map"
    control.set_active_layout("free")
    assert _coordinates(nodes, inner) == ("0", "0")

    ui.set_active_container_id(str(inner))
    assert control.get_active_layout() == "mind-map"
    assert "free_x" not in nodes.get_all(member)

    ui.set_active_container_id("")
    control.set_active_layout("mind-map")
    control.set_active_layout("free")
    assert _coordinates(nodes, outer) == (" -4 ", "+05")
    assert ui.get_container_layout(str(outer)) == "free"
    assert ui.get_container_layout(str(inner)) == "mind-map"


def test_free_move_enters_and_leaves_an_occupied_cell_without_moving_other_members(graph):
    nodes, ui, control = graph
    outside = nodes.create_node(free_x="-1", free_y="-2")
    container = nodes.create_node(type="container")
    selected = nodes.create_node(container_id=str(container), free_x=" -2 ", free_y="-02", weight="9")
    neighbor = nodes.create_node(container_id=str(container), free_x="-01", free_y="-2", h_weight="3")
    coincident = nodes.create_node(container_id=str(container), free_x="-1", free_y="-02")
    nodes.connect(selected, neighbor)
    nodes.connect(neighbor, outside)
    ui.set_active_container_id(str(container))
    ui.select_node(selected)
    ui.set_node_collapsed(selected, True)
    control.set_active_layout("free")

    assert control.move_selected_free(Direction.RIGHT) == selected

    assert nodes.get_all(selected) == {
        "container_id": str(container), "free_x": "-1", "free_y": "-02", "weight": "9",
    }
    assert nodes.get_all(neighbor) == {
        "container_id": str(container), "free_x": "-01", "free_y": "-2", "h_weight": "3",
    }
    assert control.move_selected_free(Direction.RIGHT) == selected
    assert _coordinates(nodes, selected) == ("0", "-02")
    assert _coordinates(nodes, neighbor) == ("-01", "-2")
    assert _coordinates(nodes, coincident) == ("-1", "-02")
    assert _coordinates(nodes, outside) == ("-1", "-2")
    assert nodes.list_edges() == [(selected, neighbor), (neighbor, outside)]
    assert ui.get_collapsed_node_ids() == {selected}
    assert ui.get_selected_node() == selected


@pytest.mark.parametrize("direction, stored, expected", [
    (Direction.RIGHT, {}, ("1", "0")),
    (Direction.LEFT, {"free_y": "25"}, ("-1", "0")),
    (Direction.UP, {"free_x": "25", "free_y": "invalid"}, ("0", "-1")),
    (Direction.DOWN, {"free_x": "invalid", "free_y": "25"}, ("0", "1")),
])
def test_free_move_persists_both_coordinates_from_the_effective_origin(graph, direction, stored, expected):
    nodes, ui, control = graph
    control.set_active_layout("free")
    neighbor = nodes.create_node(free_x="invalid", free_y="100")
    selected = nodes.create_node(**stored)
    nodes.connect(neighbor, selected)
    assert control.select_node(selected)

    assert control.move_selected_free(direction) == selected

    assert _coordinates(nodes, selected) == expected
    assert _coordinates(nodes, neighbor) == ("invalid", "100")
    assert ui.get_selected_node() == selected


def test_free_move_without_an_immediate_member_selected_is_a_no_op(graph):
    nodes, ui, control = graph
    container = nodes.create_node(type="container")
    outside = nodes.create_node()
    ui.set_active_container_id(str(container))
    control.set_active_layout("free")
    member = nodes.create_node(container_id=str(container))

    for selected in (None, outside):
        ui.select_node(selected)
        assert control.move_selected_free(Direction.LEFT) is None
        assert ui.get_selected_node() == selected
        assert nodes.get_all(member) == {"container_id": str(container)}
        assert nodes.get_all(outside) == {}


def test_failed_layout_persistence_rolls_back_initialization(graph, monkeypatch):
    nodes, ui, control = graph
    node = nodes.create_node(free_x="14")
    set_layout = ui.set_container_layout

    def fail_after_setting_layout(container_id, layout_id):
        assert _coordinates(nodes, node) == ("0", "0")
        set_layout(container_id, layout_id)
        raise RuntimeError("injected layout failure")

    monkeypatch.setattr(ui, "set_container_layout", fail_after_setting_layout)
    with pytest.raises(RuntimeError, match="injected layout failure"):
        control.set_active_layout("free")

    assert ui.get_container_layout("") == "mind-map"
    assert nodes.get_all(node) == {"free_x": "14"}


def test_failed_free_move_rolls_back_both_writes_for_an_incomplete_pair(graph, monkeypatch):
    nodes, ui, control = graph
    control.set_active_layout("free")
    selected = nodes.create_node(free_y="44")
    neighbor = nodes.create_node(free_x="1", free_y="0")
    new = nodes.create_node()
    ui.select_node(selected)
    set_property = nodes.set

    def fail_after_move(node_id, key, value):
        set_property(node_id, key, value)
        if (node_id, key, value) == (selected, "free_y", "0"):
            assert _coordinates(nodes, selected) == ("1", "0")
            assert _coordinates(nodes, neighbor) == ("1", "0")
            assert nodes.get_all(new) == {}
            raise RuntimeError("injected move failure")

    monkeypatch.setattr(nodes, "set", fail_after_move)
    with pytest.raises(RuntimeError, match="injected move failure"):
        control.move_selected_free(Direction.RIGHT)

    assert nodes.get_all(selected) == {"free_y": "44"}
    assert _coordinates(nodes, neighbor) == ("1", "0")
    assert nodes.get_all(new) == {}
    assert ui.get_selected_node() == selected


@pytest.mark.parametrize("direction, near, far, diagonal", [
    (Direction.LEFT, (-4, 0), (-9, 0), (-1, 1)),
    (Direction.RIGHT, (4, 0), (9, 0), (1, 1)),
    (Direction.UP, (0, -4), (0, -9), (1, -1)),
    (Direction.DOWN, (0, 4), (0, 9), (1, 1)),
])
def test_free_selection_prefers_nearest_aligned_node_across_empty_cells(
    graph, direction, near, far, diagonal,
):
    nodes, ui, control = graph

    def create(offset):
        return nodes.create_node(free_x=str(-10 + offset[0]), free_y=str(-10 + offset[1]))

    selected = create((0, 0))
    create(far)
    create(diagonal)
    target = create(near)
    ui.set_container_layout("", "free")
    ui.select_node(selected)

    assert control.move(direction) == target
    assert ui.get_selected_node() == target
    assert _coordinates(nodes, selected) == ("-10", "-10")
    assert _coordinates(nodes, target) == (str(-10 + near[0]), str(-10 + near[1]))
    assert nodes.list_edges() == []


def test_free_selection_uses_strict_half_plane_manhattan_distance_and_id_ties(graph):
    nodes, ui, control = graph
    selected = nodes.create_node(free_x="0", free_y="0")
    nodes.create_node(free_x="0", free_y="1")
    nodes.create_node(free_x="3", free_y="4")  # Closer by Euclidean distance only.
    target = nodes.create_node(free_x="1", free_y="5")
    nodes.create_node(free_x="3", free_y="-3")  # Same Manhattan distance as target.
    ui.set_container_layout("", "free")
    ui.select_node(selected)

    assert control.move(Direction.LEFT) == selected
    assert ui.get_selected_node() == selected
    assert control.move(Direction.RIGHT) == target
    assert ui.get_selected_node() == target


def test_free_selection_matches_display_members_and_ignores_collapse_and_edges(graph, monkeypatch):
    nodes, ui, control = graph
    nodes.create_node(free_x="1", free_y="0")
    container = nodes.create_node(type="container")
    selected = nodes.create_node(container_id=str(container), free_x="0", free_y="0")
    missing = nodes.create_node(container_id=str(container), free_x="1")
    invalid = nodes.create_node(container_id=str(container), free_x="2", free_y="invalid")
    target = nodes.create_node(container_id=str(container), free_x="3", free_y="0")
    duplicate = nodes.create_node(container_id=str(container), free_x="+03", free_y=" 0 ")
    nodes.connect(selected, target)
    ui.set_active_container_id(str(container))
    ui.set_container_layout(str(container), "free")
    ui.set_node_collapsed(selected, True)
    ui.select_node(selected)
    before = nodes.get_many(nodes.list_nodes(), ["free_x", "free_y", "container_id"])

    def unexpected():
        pytest.fail("free selection should not read edges or collapse state")

    with monkeypatch.context() as patch:
        patch.setattr(nodes, "list_edges", unexpected)
        patch.setattr(ui, "get_collapsed_node_ids", unexpected)
        assert control.move(Direction.RIGHT) == missing
        assert control.move(Direction.RIGHT) == invalid
        assert control.move(Direction.RIGHT) == target
        assert control.move(Direction.RIGHT) == duplicate
        assert control.move(Direction.UP) == target
        assert control.move(Direction.DOWN) == duplicate
        assert control.move(Direction.LEFT) == target
        assert control.move(Direction.LEFT) == selected

    assert ui.get_collapsed_node_ids() == {selected}
    assert nodes.list_edges() == [(selected, target)]
    assert nodes.get_many(nodes.list_nodes(), ["free_x", "free_y", "container_id"]) == before


def test_free_navigation_selects_a_node_with_only_one_stored_coordinate(graph):
    nodes, ui, control = graph
    selected = nodes.create_node(free_x="99")
    ui.set_container_layout("", "free")
    assert control.move(Direction.RIGHT) == selected
    assert control.move(Direction.LEFT) == selected
    assert ui.get_selected_node() == selected
    assert nodes.get_all(selected) == {"free_x": "99"}


def test_selection_keys_can_select_each_shared_occupant_and_continue_after_movement(graph):
    nodes, ui, control = graph
    left = nodes.create_node(free_x="0", free_y="0")
    middle = nodes.create_node(free_x="1", free_y="0")
    right = nodes.create_node(free_x="3", free_y="0")
    ui.set_container_layout("", "free")
    ui.select_node(left)

    async def exercise():
        app = ControlApp(control)
        async with app.run_test() as pilot:
            await pilot.press("l")
            assert ui.get_selected_node() == middle
            assert _coordinates(nodes, middle) == ("1", "0")

            await pilot.press("left")
            assert ui.get_selected_node() == middle
            assert _coordinates(nodes, middle) == ("0", "0")
            assert _coordinates(nodes, left) == ("0", "0")
            await pilot.press("l")
            assert ui.get_selected_node() == right
            await pilot.press("h")
            assert ui.get_selected_node() == left
            await pilot.press("l")
            assert ui.get_selected_node() == middle

            await pilot.press("right")
            assert ui.get_selected_node() == middle
            assert _coordinates(nodes, middle) == ("1", "0")
            await pilot.press("l")
            assert ui.get_selected_node() == right
            await pilot.press("h")
            assert ui.get_selected_node() == middle
            assert _coordinates(nodes, right) == ("3", "0")

    asyncio.run(exercise())


def test_connected_creation_keys_place_nodes_on_either_side_at_negative_coordinates(graph):
    nodes, ui, control = graph
    selected = nodes.create_node(free_x="-3", free_y="-4")
    ui.set_container_layout("", "free")
    ui.select_node(selected)

    async def exercise():
        app = ControlApp(control)
        async with app.run_test() as pilot:
            await pilot.press("o")
            output = ui.get_selected_node()
            assert _coordinates(nodes, output) == ("-2", "-4")
            assert nodes.list_edges() == [(selected, output)]

            ui.select_node(selected)
            await pilot.press("i")
            input_node = ui.get_selected_node()
            assert _coordinates(nodes, input_node) == ("-4", "-4")
            assert nodes.list_edges() == [(selected, output), (input_node, selected)]
            assert _coordinates(nodes, selected) == ("-3", "-4")

            await pilot.press("a")
            assert nodes.get_all(ui.get_selected_node()) == {}

    asyncio.run(exercise())


@pytest.mark.parametrize("offset, occupied, expected", [
    (1, (0,), 1),
    (-1, (0, 1), -1),
    (1, (0, 1, -1, 2), -2),
    (-1, (0, 1, -1, 2, -2), 3),
])
def test_connected_creation_searches_nearest_rows_in_the_destination_column(graph, offset, occupied, expected):
    nodes, ui, control = graph
    selected = nodes.create_node(free_x="2", free_y="-5")
    column = str(2 + offset)
    blockers = {
        nodes.create_node(free_x=column, free_y=str(-5 + row)): (column, str(-5 + row))
        for row in occupied
    }
    duplicate = nodes.create_node(free_x=column, free_y="-5")
    ui.set_container_layout("", "free")
    ui.select_node(selected)

    created = control.create_output() if offset == 1 else control.create_input()

    assert _coordinates(nodes, created) == (column, str(-5 + expected))
    assert ui.get_selected_node() == created
    assert {node: _coordinates(nodes, node) for node in blockers} == blockers
    assert _coordinates(nodes, duplicate) == (column, "-5")


def test_connected_creation_uses_only_immediate_container_members_and_ignores_collapse(graph):
    nodes, ui, control = graph
    outer = nodes.create_node(type="container", free_x="3", free_y="4")
    inner = nodes.create_node(type="container", container_id=str(outer), free_x="8", free_y="4")
    nested = nodes.create_node(container_id=str(inner), free_x="3", free_y="4")
    selected = nodes.create_node(container_id=str(outer), free_x="2", free_y="4")
    nodes.connect(inner, selected)
    ui.set_active_container_id(str(outer))
    ui.set_container_layout(str(outer), "free")
    ui.set_node_collapsed(inner, True)
    ui.select_node(selected)

    created = control.create_output()

    assert nodes.get_all(created) == {"container_id": str(outer), "free_x": "3", "free_y": "4"}
    assert nodes.list_edges() == [(inner, selected), (selected, created)]
    assert ui.get_selected_node() == created
    assert ui.get_collapsed_node_ids() == {inner}
    assert _coordinates(nodes, outer) == _coordinates(nodes, nested) == ("3", "4")


def test_connected_creation_initializes_incomplete_members_before_checking_occupancy(graph):
    nodes, ui, control = graph
    selected = nodes.create_node(free_x="invalid", free_y="17")
    blocker = nodes.create_node()
    nodes.connect(selected, blocker)
    ui.set_container_layout("", "free")
    ui.select_node(selected)

    created = control.create_output()

    assert _coordinates(nodes, selected) == ("0", "0")
    assert _coordinates(nodes, blocker) == ("1", "0")
    assert _coordinates(nodes, created) == ("1", "1")
    assert nodes.list_edges() == [(selected, blocker), (selected, created)]
    assert ui.get_selected_node() == created


def test_failed_connected_creation_rolls_back_initialization_node_and_connection(graph, monkeypatch):
    nodes, ui, control = graph
    selected = nodes.create_node(free_y="11")
    ui.set_container_layout("", "free")
    ui.select_node(selected)
    connect = nodes.connect

    def fail_after_connect(source, target):
        connect(source, target)
        assert _coordinates(nodes, source) == ("-1", "0")
        assert _coordinates(nodes, target) == ("0", "0")
        assert nodes.list_edges() == [(source, target)]
        raise RuntimeError("injected connection failure")

    monkeypatch.setattr(nodes, "connect", fail_after_connect)
    with pytest.raises(RuntimeError, match="injected connection failure"):
        control.create_input()

    assert nodes.list_nodes() == [selected]
    assert nodes.list_edges() == []
    assert nodes.get_all(selected) == {"free_y": "11"}
    assert ui.get_selected_node() == selected
