import random
from fractions import Fraction
from math import inf, nan

import pytest

if __package__:
    from homework_8.dijkstra.solution import main
else:
    from solution import main


def oracle(graph, start):
    """Bellman-Ford with a full scan of all edges on each pass."""
    distances = dict.fromkeys(graph, inf)
    edges = []
    for source, neighbors in graph.items():
        for target, weight in neighbors:
            distances.setdefault(target, inf)
            edges.append((source, target, weight))
    distances[start] = 0

    for _ in range(len(distances) - 1):
        changed = False
        for source, target, weight in edges:
            if distances[source] == inf:
                continue
            candidate = distances[source] + weight
            if candidate < distances[target]:
                distances[target] = candidate
                changed = True
        if not changed:
            break

    return distances


MANUAL_CASES = [
    pytest.param({"a": []}, "a", {"a": 0}, id="isolated-start"),
    pytest.param({0: [(1, 7)]}, 1, {0: inf, 1: 0}, id="start-without-key"),
    pytest.param(
        {0: [], 1: [(2, 5)], 3: []},
        0,
        {0: 0, 1: inf, 2: inf, 3: inf},
        id="unreachable-neighbor-without-key",
    ),
    pytest.param(
        {
            "A": [("B", 9), ("C", 2)],
            "B": [("D", 2)],
            "C": [("B", 1), ("D", 10)],
            "D": [("E", 0)],
            "X": [],
        },
        "A",
        {"A": 0, "B": 3, "C": 2, "D": 5, "E": 5, "X": inf},
        id="cheaper-detours",
    ),
    pytest.param(
        {0: [(1, 20), (1, 3), (1, 8)], 1: [(2, 1)], 2: [(0, 1)]},
        0,
        {0: 0, 1: 3, 2: 4},
        id="parallel-edges",
    ),
    pytest.param(
        {0: [(0, 0), (1, 0)], 1: [(0, 0), (2, 0)], 2: [(1, 0), (3, 4)]},
        0,
        {0: 0, 1: 0, 2: 0, 3: 4},
        id="zero-weight-cycle-and-loop",
    ),
    pytest.param(
        {None: [(7, 1), ("x", 1), ((0,), 1)], 7: [((0,), 0)], "x": [(7, 0)]},
        None,
        {None: 0, 7: 1, "x": 1, (0,): 1},
        id="equal-distances-mixed-labels",
    ),
    pytest.param(
        {0: [(1, 10**400)], 1: [(0, 10**400), (2, 1)]},
        0,
        {0: 0, 1: 10**400, 2: 10**400 + 1},
        id="large-integer-weights",
    ),
]


@pytest.mark.parametrize("graph, start, expected", MANUAL_CASES)
def test_manual(graph, start, expected):
    assert main(graph, start) == expected


def test_fractional_weights():
    graph = {0: [(1, 0.1), (2, 0.4)], 1: [(2, 0.2)], 2: [(3, -0.0)]}
    assert main(graph, 0) == pytest.approx({0: 0, 1: 0.1, 2: 0.3, 3: 0.3})


def test_zero_float_preserves_large_integer_distance():
    weight = 2**53 + 1
    graph = {0: [(1, weight)], 1: [(2, 0.0)]}
    assert main(graph, 0) == {0: 0, 1: weight, 2: weight}


def test_sum_of_finite_floats_beyond_float_range():
    weight = 1e308
    graph = {0: [(1, weight)], 1: [(2, weight)], 3: []}
    assert main(graph, 0) == {0: 0, 1: int(weight), 2: 2 * int(weight), 3: inf}


def test_large_integer_with_fractional_edge():
    weight = 10**400
    graph = {0: [(1, weight), (2, weight + 1)], 1: [(2, 0.5)]}
    assert main(graph, 0) == {0: 0, 1: weight, 2: Fraction(2 * weight + 1, 2)}


@pytest.mark.parametrize("graph", [{}, {0: [(1, 5)]}])
def test_unknown_start(graph):
    with pytest.raises(ValueError, match="start"):
        main(graph, 2)


@pytest.mark.parametrize(
    "weight", [-1, -0.5, inf, -inf, nan], ids=["negative", "fraction", "inf", "-inf", "nan"]
)
@pytest.mark.parametrize("source", ["start", "unreachable"])
def test_invalid_weights(weight, source):
    graph = {"start": [], "unreachable": []}
    graph[source].append(("target", weight))

    with pytest.raises(ValueError, match="weights"):
        main(graph, "start")


def generate_graph(n, extra_edges, group_count, rng):
    vertices = list(range(n))
    rng.shuffle(vertices)
    groups = [vertices[offset::group_count] for offset in range(group_count)]
    graph = {vertex: [] for vertex in vertices if rng.randrange(4)}
    start = vertices[0]
    graph.setdefault(start, [])

    # Every group has paths from its first vertex to all other group members.
    for group in groups:
        for i in range(1, len(group)):
            source = group[rng.randrange(i)]
            graph.setdefault(source, []).append((group[i], rng.randrange(40)))

    for _ in range(extra_edges):
        group = rng.choice(groups)
        source = rng.choice(group)
        target = rng.choice(group)
        graph.setdefault(source, []).append((target, rng.randrange(40)))

    return graph, start


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize(
    "n, extra_edges, group_count",
    [
        (20, 5, 4),
        (100, 800, 2),
        (250, 10_000, 1),
        (5_000, 30_000, 1),
        (15_000, 45_000, 5),
    ],
)
def test_generated_against_oracle(n, extra_edges, group_count, seed):
    graph, start = generate_graph(n, extra_edges, group_count, random.Random(seed))
    assert main(graph, start) == oracle(graph, start)


def test_many_improvements_to_same_vertex():
    n = 15_000
    target = n + 1
    graph = {0: [(target, 4 * n)], target: [(target + 1, 1)]}
    for vertex in range(1, n + 1):
        graph[0].append((vertex, vertex))
        graph[vertex] = [(target, 3 * n - 2 * vertex)]

    expected = {vertex: vertex for vertex in range(n + 1)}
    expected[target] = 2 * n
    expected[target + 1] = 2 * n + 1
    assert main(graph, 0) == expected


def test_input_not_mutated():
    graph = {0: [(1, 2), (2, 0)], 1: [(0, 3)]}
    snapshot = {vertex: edges.copy() for vertex, edges in graph.items()}

    main(graph, 0)

    assert graph == snapshot


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
