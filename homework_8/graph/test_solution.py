import random
from collections import Counter, defaultdict

import pytest

if __package__:
    from homework_8.graph.solution import main
else:
    from solution import main


def oracle(graph):
    """Union-find with path compression and union by size."""
    vertices = set(graph)
    parent = {vertex: vertex for vertex in vertices}
    sizes = dict.fromkeys(vertices, 1)

    def find(vertex):
        while vertex != parent[vertex]:
            parent[vertex] = parent[parent[vertex]]
            vertex = parent[vertex]
        return vertex

    for vertex, neighbors in graph.items():
        for neighbor in neighbors:
            root, other_root = find(vertex), find(neighbor)
            if root == other_root:
                continue
            if sizes[root] < sizes[other_root]:
                root, other_root = other_root, root
            parent[other_root] = root
            sizes[root] += sizes[other_root]

    groups = defaultdict(list)
    for vertex in vertices:
        groups[find(vertex)].append(vertex)
    return list(groups.values())


def normalize(components):
    vertices = [vertex for component in components for vertex in component]
    assert len(vertices) == len(set(vertices))
    return Counter(frozenset(component) for component in components)


MANUAL_CASES = [
    pytest.param({}, [], id="empty"),
    pytest.param({1: []}, [[1]], id="one-isolated"),
    pytest.param({3: [], 1: [], 2: []}, [[1], [2], [3]], id="all-isolated"),
    pytest.param({1: [1, 1]}, [[1]], id="self-loops"),
    pytest.param({1: [2, 2], 2: [1, 1]}, [[1, 2]], id="parallel-edges"),
    pytest.param(
        {0: [1, 2], 1: [0, 2, 3], 2: [0, 1], 3: [1], 4: [5], 5: [4], 6: []},
        [[0, 1, 2, 3], [4, 5], [6]],
        id="cycle-tree-and-isolated",
    ),
    pytest.param(
        {2: [1, 3, 4, 5], 1: [2], 3: [2], 4: [2], 5: [2]},
        [[1, 2, 3, 4, 5]],
        id="star",
    ),
    pytest.param(
        {"a": [None], "b": [None], 10: [], None: ["a", "b"]},
        [["a", "b", None], [10]],
        id="shared-neighbor",
    ),
    pytest.param(
        {None: [(1, 2), "a"], (1, 2): [None, "a"], "a": [None, (1, 2)], -5: []},
        [[None, (1, 2), "a"], [-5]],
        id="mixed-labels",
    ),
]


@pytest.mark.parametrize("graph, expected", MANUAL_CASES)
def test_manual(graph, expected):
    assert normalize(main(graph)) == normalize(expected)


def generate_graph(n, edge_count, group_count, rng):
    vertices = list(range(n))
    rng.shuffle(vertices)
    groups = [vertices[offset::group_count] for offset in range(group_count)]
    graph = {vertex: [] for vertex in vertices}

    for _ in range(edge_count):
        group = rng.choice(groups)
        source = rng.choice(group)
        target = rng.choice(group)
        graph[source].append(target)
        if source != target:
            graph[target].append(source)

    return graph


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize(
    "n, edge_count, group_count",
    [
        (25, 12, 1),
        (80, 300, 4),
        (150, 8_000, 1),
        (5_000, 30_000, 32),
        (30_000, 90_000, 128),
    ],
)
def test_generated_against_oracle(n, edge_count, group_count, seed):
    graph = generate_graph(n, edge_count, group_count, random.Random(seed))
    assert normalize(main(graph)) == normalize(oracle(graph))


def test_long_chain():
    n = 50_000
    graph = {vertex: [] for vertex in range(n)}
    for vertex in range(1, n):
        graph[vertex - 1].append(vertex)
        graph[vertex].append(vertex - 1)
    assert normalize(main(graph)) == normalize([list(range(n))])


def test_input_not_mutated():
    graph = {2: [1], 1: [2, 3], 3: [1, 4], 4: [3]}
    snapshot = {vertex: neighbors.copy() for vertex, neighbors in graph.items()}

    main(graph)

    assert graph == snapshot


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
