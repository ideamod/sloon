from contextlib import closing
import sqlite3

import pytest

from systems.control import open_control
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


def test_initializes_from_the_fully_expanded_weighted_mind_map(graph):
    nodes, ui, control = graph
    lower = nodes.create_node(weight="-2")
    root = nodes.create_node(h_weight="5")
    higher = nodes.create_node(weight="3")
    leaf = nodes.create_node()
    disconnected = nodes.create_node()
    nodes.connect(lower, root)
    nodes.connect(root, higher)
    nodes.connect(higher, leaf)
    ui.set_node_collapsed(root, True)
    ui.set_node_collapsed(higher, True)
    ui.select_node(leaf)

    control._initialize_free_coordinates("")

    assert _coordinates(nodes, root) == ("0", "0")
    assert _coordinates(nodes, higher) == ("1", "0")
    assert _coordinates(nodes, leaf) == ("2", "0")
    assert _coordinates(nodes, lower) == ("1", "1")
    assert _coordinates(nodes, disconnected) == ("0", "2")
    assert nodes.get(lower, "weight") == "-2"
    assert nodes.get(higher, "weight") == "3"
    assert nodes.get(root, "h_weight") == "5"
    assert nodes.list_edges() == [(lower, root), (root, higher), (higher, leaf)]
    assert ui.get_collapsed_node_ids() == {root, higher}
    assert ui.get_selected_node() == leaf


def test_preserves_valid_pairs_and_replaces_both_values_of_incomplete_pairs(graph):
    nodes, _, control = graph
    missing_y = nodes.create_node(free_x="88")
    invalid_x = nodes.create_node(free_x="1.5", free_y="99")
    manually_placed = nodes.create_node(free_x=" -7 ", free_y="+004")
    coincident = nodes.create_node(free_x="-7", free_y="4")

    control._initialize_free_coordinates("")

    assert _coordinates(nodes, missing_y) == ("0", "0")
    assert _coordinates(nodes, invalid_x) == ("0", "1")
    assert _coordinates(nodes, manually_placed) == (" -7 ", "+004")
    assert _coordinates(nodes, coincident) == ("-7", "4")


@pytest.mark.parametrize("reserve_below", [False, True])
def test_resolves_collisions_by_distance_and_reserves_new_assignments(graph, reserve_below):
    nodes, _, control = graph
    first = nodes.create_node()
    second = nodes.create_node()
    cells = [(0, 0), (0, -1), (-1, 0), (1, 0)]
    if reserve_below:
        cells.append((0, 1))
    reserved = {
        nodes.create_node(free_x=str(x), free_y=str(y)): (str(x), str(y))
        for x, y in cells
    }

    control._initialize_free_coordinates("")

    assert _coordinates(nodes, first) == (("0", "-2") if reserve_below else ("0", "1"))
    assert _coordinates(nodes, second) == ("-1", "1")
    assert {node_id: _coordinates(nodes, node_id) for node_id in reserved} == reserved


def test_initializes_only_immediate_members_of_the_specified_container(graph):
    nodes, ui, control = graph
    outer = nodes.create_node(type="container")
    inner = nodes.create_node(type="container", container_id=str(outer))
    member = nodes.create_node(container_id=str(outer))
    nested_member = nodes.create_node(container_id=str(inner), free_x="0", free_y="0")
    other = nodes.create_node()
    nodes.connect(inner, member)
    nodes.connect(member, other)
    ui.set_active_container_id(str(inner))

    control._initialize_free_coordinates(str(outer))

    assert _coordinates(nodes, inner) == ("0", "0")
    assert _coordinates(nodes, member) == ("1", "0")
    assert nodes.get_all(outer) == {"type": "container"}
    assert nodes.get_all(other) == {}
    assert nodes.get_all(nested_member) == {
        "container_id": str(inner), "free_x": "0", "free_y": "0",
    }

    control._initialize_free_coordinates("")

    assert _coordinates(nodes, outer) == ("0", "0")
    assert _coordinates(nodes, other) == ("0", "1")
    assert nodes.get(member, "container_id") == str(outer)
    assert nodes.get(inner, "container_id") == str(outer)
    assert _coordinates(nodes, inner) == ("0", "0")
    assert ui.get_active_container_id() == str(inner)


def test_invalid_container_id_does_not_initialize_the_root(graph):
    nodes, _, control = graph
    root_member = nodes.create_node()

    with pytest.raises(ValueError, match="invalid container ID"):
        control._initialize_free_coordinates(str(root_member))

    assert nodes.get_all(root_member) == {}


def test_repeated_initialization_writes_only_for_new_nodes(graph, monkeypatch):
    nodes, _, control = graph
    original = nodes.create_node()
    control._initialize_free_coordinates("")

    writes = []
    set_property = nodes.set

    def record_write(node_id, key, value):
        writes.append((node_id, key, value))
        set_property(node_id, key, value)

    monkeypatch.setattr(nodes, "set", record_write)
    control._initialize_free_coordinates("")
    assert writes == []

    new = nodes.create_node()
    control._initialize_free_coordinates("")
    assert writes == [(new, "free_x", "0"), (new, "free_y", "1")]
    assert _coordinates(nodes, original) == ("0", "0")


def test_rolls_back_completed_pairs_and_partial_writes_on_failure(graph, monkeypatch):
    nodes, _, control = graph
    first = nodes.create_node()
    second = nodes.create_node(free_x="bad", free_y="42")
    set_property = nodes.set

    def fail_after_writing_second_x(node_id, key, value):
        set_property(node_id, key, value)
        if (node_id, key) == (second, "free_x"):
            assert _coordinates(nodes, first) == ("0", "0")
            assert _coordinates(nodes, second) == ("0", "42")
            raise RuntimeError("injected write failure")

    monkeypatch.setattr(nodes, "set", fail_after_writing_second_x)
    with pytest.raises(RuntimeError, match="injected write failure"):
        control._initialize_free_coordinates("")

    assert nodes.get_all(first) == {}
    assert _coordinates(nodes, second) == ("bad", "42")
