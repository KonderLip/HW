import random
from collections import deque
from itertools import product

import pytest

if __package__:
    from homework_8.dag.solution import main
else:
    from solution import main


def oracle(graph):
    """Detect a cycle with Kahn's algorithm."""
    indegree = dict.fromkeys(graph, 0)
    for neighbors in graph.values():
        for neighbor in neighbors:
            indegree[neighbor] = indegree.get(neighbor, 0) + 1

    queue = deque(vertex for vertex, degree in indegree.items() if degree == 0)
    processed = 0
    while queue:
        vertex = queue.popleft()
        processed += 1
        for neighbor in graph.get(vertex, ()):
            indegree[neighbor] -= 1
            if indegree[neighbor] == 0:
                queue.append(neighbor)

    return processed != len(indegree)


def assert_topological_order(graph, order):
    assert order is not None
    vertices = set(graph)
    vertices.update(neighbor for neighbors in graph.values() for neighbor in neighbors)
    assert len(order) == len(vertices)
    assert set(order) == vertices

    position = {vertex: i for i, vertex in enumerate(order)}
    for vertex, neighbors in graph.items():
        for neighbor in neighbors:
            assert position[vertex] < position[neighbor]


def assert_cycle(graph, cycle):
    assert cycle is not None
    assert len(cycle) >= 2
    assert cycle[0] == cycle[-1]
    assert len(set(cycle[:-1])) == len(cycle) - 1
    for vertex, neighbor in zip(cycle, cycle[1:]):
        assert neighbor in graph.get(vertex, ())


def assert_result(graph, has_cycle):
    cycle, order = main(graph)
    if has_cycle:
        assert order is None
        assert_cycle(graph, cycle)
    else:
        assert cycle is None
        assert_topological_order(graph, order)


MANUAL_CASES = [
    pytest.param({}, False, id="empty"),
    pytest.param({0: []}, False, id="isolated"),
    pytest.param({0: [1], 2: []}, False, id="sink-without-key"),
    pytest.param({0: [0]}, True, id="self-loop"),
    pytest.param({0: [1], 1: [0]}, True, id="two-vertex-cycle"),
    pytest.param({0: [1, 1], 1: [2, 2]}, False, id="parallel-edges"),
    pytest.param(
        {"A": ["B", "C"], "B": ["D"], "C": ["D", "E"], "F": ["C"]},
        False,
        id="edges-to-finished-vertices",
    ),
    pytest.param(
        {"A": ["B", "C"], "B": ["D"], "C": ["D", "E"], "D": ["B"], "F": ["C"]},
        True,
        id="cycle-after-path-prefix",
    ),
    pytest.param(
        {0: [1], 1: [], 2: [], 3: [4], 4: [5], 5: [3]},
        True,
        id="cycle-in-other-component",
    ),
    pytest.param(
        {0: [1, 2], 1: [], 2: [3], 3: [2, 0]},
        True,
        id="multiple-cycles-after-acyclic-branch",
    ),
    pytest.param(
        {None: ["end", (1,)], (1,): ["end"], "separate": []},
        False,
        id="mixed-labels",
    ),
    pytest.param({None: [None]}, True, id="none-label-in-cycle"),
]


@pytest.mark.parametrize("graph, has_cycle", MANUAL_CASES)
def test_manual(graph, has_cycle):
    assert_result(graph, has_cycle)


def test_all_directed_graphs_on_three_vertices():
    edges = list(product(range(3), repeat=2))
    for mask in range(1 << len(edges)):
        graph = {0: [], 1: [], 2: []}
        for bit, (source, target) in enumerate(edges):
            if mask & (1 << bit):
                graph[source].append(target)
        assert_result(graph, oracle(graph))


def generate_graph(n, edge_count, has_cycle, rng):
    order = list(range(n))
    rng.shuffle(order)
    keys = rng.sample(order, n)
    graph = {vertex: [] for vertex in keys}

    for _ in range(edge_count):
        source, target = sorted(rng.sample(range(n), 2))
        graph[order[source]].append(order[target])

    if has_cycle:
        length = rng.randint(2, min(n, 30))
        cycle = [order[i] for i in sorted(rng.sample(range(n), length))]
        for source, target in zip(cycle, cycle[1:]):
            graph[source].append(target)
        graph[cycle[-1]].append(cycle[0])

    for vertex in keys:
        if graph[vertex]:
            rng.shuffle(graph[vertex])
        elif rng.randrange(4) == 0:
            del graph[vertex]

    return graph


@pytest.mark.parametrize("seed", range(2))
@pytest.mark.parametrize("has_cycle", [False, True], ids=["dag", "cycle"])
@pytest.mark.parametrize(
    "n, edge_count", [(8, 6), (60, 250), (200, 8_000), (15_000, 65_000)]
)
def test_generated_against_oracle(n, edge_count, has_cycle, seed):
    graph = generate_graph(n, edge_count, has_cycle, random.Random(seed))
    expected = oracle(graph)
    assert expected == has_cycle
    assert_result(graph, expected)


@pytest.mark.parametrize("has_cycle", [False, True], ids=["dag", "cycle"])
def test_deep_chain(has_cycle):
    n = 50_000
    graph = {vertex: [vertex + 1] for vertex in range(n - 1)}
    if has_cycle:
        graph[n - 1] = [n // 2]

    assert_result(graph, has_cycle)


def test_input_not_mutated():
    graph = {0: [1, 2], 1: [2], 2: [1]}
    snapshot = {vertex: neighbors.copy() for vertex, neighbors in graph.items()}

    main(graph)

    assert graph == snapshot


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
