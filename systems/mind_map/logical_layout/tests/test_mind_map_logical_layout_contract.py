"""Contract tests for logical positions in an ordered display forest."""

import pytest

from systems.mind_map.logical_layout import calculate_mind_map_layout
from systems.mind_map.logical_layout.spec.schema import ComponentLayout, MindMapLogicalLayout, NodePlacement
from systems.mind_map.projection.spec.schema import DisplayForest


def _uneven_forest():
    return DisplayForest(
        roots=(10, 9),
        children={
            1: (), 2: (), 3: (), 4: (3, 2), 5: (4,), 6: (1,), 7: (8,), 8: (),
            9: (7,), 10: (6, 5),
        },
    )


def test_places_children_after_complete_sibling_subtrees():
    result = calculate_mind_map_layout(_uneven_forest())
    assert result.layout.components[0].placements == (
        NodePlacement(10, 0, 0),
        NodePlacement(6, 1, 0), NodePlacement(5, 1, 1),
        NodePlacement(1, 2, 0), NodePlacement(4, 2, 1),
        NodePlacement(3, 3, 1), NodePlacement(2, 3, 2),
    )
    assert result.layout.components[1].placements == (
        NodePlacement(9, 0, 0), NodePlacement(7, 1, 0), NodePlacement(8, 2, 0),
    )
    assert [component.row_count for component in result.layout.components] == [3, 1]
    assert result.layout.occupied_columns == (0, 1, 2, 3)
    assert result.layout.node_ids == frozenset(range(1, 11))
    for component_index, component in enumerate(result.layout.components):
        for placement in component.placements:
            assert result.get_component(placement.node_id) == component_index
            assert result.get_column(placement.node_id) == placement.column
            assert result.get_position(placement.node_id) == placement.row


def test_sibling_uses_the_height_of_a_preceding_deep_branch():
    result = calculate_mind_map_layout(DisplayForest(
        (1,),
        {1: (2, 3, 9), 2: (4,), 3: (8,), 4: (5, 6), 5: (), 6: (7,), 7: (), 8: (), 9: ()},
    ))
    assert result.get_position(2) == result.get_position(5) == 0
    assert result.get_position(6) == result.get_position(7) == 1
    assert result.get_position(3) == result.get_position(8) == 2
    assert result.get_position(9) == 3
    assert result.layout.components[0].row_count == 4


def test_navigation_uses_global_rows_and_prefers_the_upper_node_on_ties():
    result = calculate_mind_map_layout(_uneven_forest())
    assert result.right(10) == 6
    assert result.left(2) == 4  # Equidistant from the next tree's node 8.
    assert result.right(1) == 3
    assert result.down(5) == 7
    assert result.up(7) == 5
    assert result.up(10) is None
    assert result.right(2) is None
    assert result.down(9) is None
    assert result.left(9) is None


def test_empty_forest_and_unknown_node_queries():
    result = calculate_mind_map_layout(DisplayForest((), {}))
    assert result.layout.components == ()
    for query in (result.get_component, result.get_column, result.get_position,
                  result.left, result.right, result.up, result.down):
        with pytest.raises(KeyError):
            query(1)


def test_deep_tree_has_no_recursion_limit():
    node_count = 1200
    children = {node: (node + 1,) for node in range(node_count - 1)}
    children[node_count - 1] = ()
    result = calculate_mind_map_layout(DisplayForest((0,), children))
    assert result.get_position(node_count - 1) == 0
    assert result.get_column(node_count - 1) == node_count - 1


@pytest.mark.parametrize(
    "forest",
    [
        DisplayForest((1,), {}),
        DisplayForest((1,), {1: (), 2: ()}),
        DisplayForest((1,), {1: (2,), 2: (1,)}),
        DisplayForest((1, 2), {1: (2,), 2: ()}),
        DisplayForest((True,), {1: ()}),
    ],
)
def test_rejects_malformed_forest(forest):
    with pytest.raises(ValueError):
        calculate_mind_map_layout(forest)


def test_snapshot_materializes_compact_columns():
    component = ComponentLayout(((), (30, 10), (), (20,)))
    layout = MindMapLogicalLayout((component,))

    assert component.row_indices == ((), (0, 1), (), (0,))
    assert component.placements == (
        NodePlacement(30, 1, 0), NodePlacement(10, 1, 1), NodePlacement(20, 3, 0),
    )
    assert component.row_count == 2
    assert layout.occupied_columns == (1, 3)


@pytest.mark.parametrize("rows", [(), ((0,),), ((0, 0),), ((1, 0),), ((-1, 0),), ((0, True),)])
def test_snapshot_rejects_invalid_row_indices(rows):
    with pytest.raises(ValueError):
        ComponentLayout(((1, 2),), row_indices=rows)


def test_snapshot_rejects_duplicate_nodes():
    with pytest.raises(ValueError):
        MindMapLogicalLayout((ComponentLayout(((1,),)), ComponentLayout(((1,),))))
