"""Contract tests for the display forest projection."""

import pytest

from systems.mind_map.projection import calculate_reveal_plan, calculate_mind_map_projection


def test_depth_first_neighbors_use_weight_and_id_order():
    nodes = [9, 8, 7, 6, 5, 4, 3, 2, 1]
    edges = [(4, 1), (4, 8), (4, 3), (5, 3), (2, 4), (2, 3), (7, 6)]
    properties = {
        1: {"h_weight": "20"},
        4: {"weight": "10"},
        6: {"weight": "8", "h_weight": "1"},
        2: {"weight": "1"},
        3: {"weight": "1"},
        5: {"weight": "invalid"},
        8: {"h_weight": "19"},
        9: {"weight": "-1"},
    }
    graph = calculate_mind_map_projection(nodes, edges, set(), properties)

    assert graph.forest.roots == (6, 1, 9)
    assert graph.forest.children == {
        1: (4,), 4: (2, 8), 2: (3,), 3: (5,), 5: (), 8: (), 6: (7,), 7: (), 9: (),
    }
    assert graph.nodes == (6, 7, 1, 4, 2, 3, 5, 8, 9)
    assert graph.edges == ((4, 1), (4, 8), (5, 3), (2, 4), (2, 3), (7, 6))
    assert graph.omitted_edges == ((4, 3),)
    assert graph.omitted_node_ids == {3, 4}
    shuffled = calculate_mind_map_projection(nodes[::-1], edges[::-1], set(), properties)
    assert shuffled.forest == graph.forest
    assert shuffled.omitted_edges == graph.omitted_edges


def test_root_weights_reorder_components_without_changing_roots():
    nodes = [8, 4, 7, 2, 3, 6, 1]
    edges = [(2, 1), (1, 3), (1, 4), (8, 7)]
    properties = {
        1: {"weight": "-8", "h_weight": "1"}, 2: {"weight": "9"}, 3: {"weight": "1"},
        4: {"weight": "invalid"}, 6: {"weight": "20"}, 7: {"h_weight": "1"},
        8: {"weight": "30"},
    }
    before = calculate_mind_map_projection(nodes, edges, set(), properties)
    properties.update({
        2: {"weight": "-9"}, 3: {"weight": "11"}, 8: {"weight": "1"},
    })
    reordered_branches = calculate_mind_map_projection(nodes, edges, set(), properties)
    properties.update({
        1: {"weight": "9", "h_weight": "1"}, 6: {"weight": "-30"},
        7: {"weight": "9", "h_weight": "1"},
    })
    after = calculate_mind_map_projection(nodes, edges, set(), properties)

    assert before.forest.roots == before.visible_forest.roots == (6, 7, 1)
    assert reordered_branches.forest.roots == before.forest.roots
    assert after.forest.roots == after.visible_forest.roots == (1, 7, 6)
    assert before.nodes == (6, 7, 8, 1, 2, 3, 4)
    assert after.nodes == (1, 3, 4, 2, 7, 8, 6)
    assert before.forest.children[1] == (2, 3, 4)
    assert reordered_branches.forest.children == after.forest.children
    assert reordered_branches.forest.children[1] == (3, 4, 2)


def test_horizontal_weight_precedes_incoming_connections_then_node_id():
    nodes = [4, 3, 2, 1]
    edges = [(3, 1), (2, 1), (1, 4)]
    properties = {1: {"h_weight": "invalid", "weight": "100"}}

    def root():
        return calculate_mind_map_projection(nodes, edges, set(), properties).forest.roots

    assert root() == (2,)
    properties[1]["h_weight"] = "+2"
    assert root() == (1,)
    properties[1]["h_weight"] = "-1"
    properties[2] = {"h_weight": "-3", "weight": "1000"}
    assert root() == (3,)


def test_collapse_and_reveal_follow_tree_parentage_across_original_directions():
    nodes = [1, 2, 3, 4, 5]
    edges = [(2, 1), (2, 3), (3, 4), (1, 5)]
    properties = {1: {"h_weight": "1"}}
    expanded = calculate_mind_map_projection(nodes, edges, set(), properties)
    collapsed = calculate_mind_map_projection(nodes, edges, {1, 2, 3, 4, 99}, properties)

    assert expanded.forest == collapsed.forest
    assert collapsed.nodes == (1,)
    assert collapsed.edges == ()
    assert collapsed.visible_forest.children == {1: ()}
    assert collapsed.collapsed_branch_ids == {1}
    assert collapsed.omitted_edges == ()
    assert collapsed.omitted_node_ids == set()
    assert calculate_reveal_plan(collapsed, 4) == (1, 2, 3)
    assert calculate_reveal_plan(collapsed, 1) == ()
    assert calculate_reveal_plan(collapsed, 5) == (1,)
    assert calculate_reveal_plan(collapsed, 99) is None
    with pytest.raises(ValueError):
        calculate_reveal_plan(collapsed, True)


def test_omissions_survive_collapse_but_are_recomputed_after_a_graph_change():
    nodes = [1, 2, 3]
    edges = [(1, 2), (2, 3), (1, 3)]

    hidden = calculate_mind_map_projection(nodes, edges, {2})
    assert hidden.nodes == (1, 2)
    assert hidden.edges == ((1, 2),)
    assert hidden.omitted_edges == ((1, 3),)
    assert hidden.omitted_node_ids == {1, 3}
    assert calculate_reveal_plan(hidden, 3) == (2,)

    changed = calculate_mind_map_projection(nodes, [(1, 2), (1, 3)], {2})
    assert changed.nodes == (1, 2, 3)
    assert changed.omitted_edges == ()
    assert changed.omitted_node_ids == set()
    assert changed.collapsed_branch_ids == set()
    assert edges == [(1, 2), (2, 3), (1, 3)]


def test_cycles_reciprocal_edges_and_self_loops_are_valid_stored_connections():
    graph = calculate_mind_map_projection(
        [3, 1, 2], [(3, 1), (2, 1), (1, 2), (2, 3), (2, 2)], set()
    )
    assert graph.nodes == (1, 2, 3)
    assert graph.edges == ((1, 2), (2, 3))
    assert graph.omitted_edges == ((2, 1), (2, 2), (3, 1))
    assert graph.omitted_node_ids == {1, 2, 3}


def test_empty_graph():
    graph = calculate_mind_map_projection([], [], {10})
    assert graph.nodes == graph.edges == graph.forest.roots == ()
    assert graph.forest.children == {}
    assert graph.omitted_node_ids == set()


@pytest.mark.parametrize(
    ("nodes", "edges", "collapsed"),
    [
        ((1,), [], set()), ([True], [], set()), ([1, 1], [], set()),
        ([1], (), set()), ([1], [(1, 2)], set()), ([1], [[1, 1]], set()),
        ([1], [(1,)], set()), ([1], [(1, True)], set()), ([1], [(1, 1)] * 2, set()),
        ([1], [], []), ([1], [], {True}),
    ],
)
def test_rejects_malformed_input(nodes, edges, collapsed):
    with pytest.raises(ValueError):
        calculate_mind_map_projection(nodes, edges, collapsed)
