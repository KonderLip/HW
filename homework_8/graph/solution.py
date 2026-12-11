from collections import deque
from typing import Hashable, TypeVar


Vertex = TypeVar("Vertex", bound=Hashable)


def main(graph: dict[Vertex, list[Vertex]]) -> list[list[Vertex]]:
    """Return the connected components of an undirected graph."""
    components = []

    visited = set()
    for start in graph:
        if start in visited:
            continue

        component = []
        queue = deque([start])
        visited.add(start)
        while queue:
            vertex = queue.popleft()
            component.append(vertex)
            for neighbor in graph[vertex]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        components.append(component)

    return components


if __name__ == "__main__":
    graph = {
        "A": ["B", "C"],
        "B": ["A", "C", "D"],
        "C": ["A", "B"],
        "D": ["B"],
        "E": [],
        "F": ["G"],
        "G": ["F"],
    }
    print(main(graph))
