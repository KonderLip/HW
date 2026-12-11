from typing import Hashable, Iterator, TypeVar


Vertex = TypeVar("Vertex", bound=Hashable)


def main(
    graph: dict[Vertex, list[Vertex]],
) -> tuple[list[Vertex] | None, list[Vertex] | None]:
    """Return (cycle, None) or (None, topological_order)."""
    active: dict[Vertex, int] = {}
    finished = set()
    order = []

    for start in graph:
        if start in finished:
            continue

        active[start] = 0
        stack: list[tuple[Vertex, Iterator[Vertex]]] = [(start, iter(graph[start]))]
        while stack:
            vertex, neighbors = stack[-1]
            for neighbor in neighbors:
                if neighbor in finished:
                    continue

                position = active.get(neighbor)
                if position is not None:
                    cycle = [stack[i][0] for i in range(position, len(stack))]
                    cycle.append(neighbor)
                    return cycle, None

                active[neighbor] = len(stack)
                stack.append((neighbor, iter(graph.get(neighbor, ()))))
                break
            else:
                stack.pop()
                del active[vertex]
                finished.add(vertex)
                order.append(vertex)

    order.reverse()
    return None, order


if __name__ == "__main__":
    graph = {
        "A": ["B", "C"],
        "B": ["D"],
        "C": ["D", "E"],
        "F": ["C"],
    }
    print(main(graph))
    print(main({**graph, "D": ["B"]}))
