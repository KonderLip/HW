from collections import defaultdict, deque
from itertools import chain
from typing import Hashable, TypeVar


Vertex = TypeVar("Vertex", bound=Hashable)


def main(graph: dict[Vertex, list[Vertex]]) -> list[list[Vertex]]:
    """Return the connected components of an undirected graph."""
    incoming = defaultdict(list, {vertex: [] for vertex in graph})
    for vertex, neighbors in graph.items():
        for neighbor in neighbors:
            incoming[neighbor].append(vertex)

    visited = set()
    components = []
    for start in incoming:
        if start in visited:
            continue

        component = []
        queue = deque([start])
        visited.add(start)
        while queue:
            vertex = queue.popleft()
            component.append(vertex)
            for neighbor in chain(graph.get(vertex, ()), incoming[vertex]):
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        components.append(component)

    return components


if __name__ == "__main__":
    graph = {
        "A": ["B", "C"],
        "B": ["A", "C"],
        "C": ["B"],
        "D": ["B"],
        "E": [],
        "F": ["G"],
    }
    print(main(graph))
