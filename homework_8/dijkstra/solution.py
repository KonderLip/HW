from fractions import Fraction
from heapq import heappop, heappush
from itertools import count
from math import inf
from typing import Hashable, TypeVar


Vertex = TypeVar("Vertex", bound=Hashable)
Weight = int | float
Distance = int | float | Fraction


def main(
    graph: dict[Vertex, list[tuple[Vertex, Weight]]],
    start: Vertex,
) -> dict[Vertex, Distance]:
    """Return the shortest distances from start to all vertices."""
    distances: dict[Vertex, Distance] = {vertex: inf for vertex in graph}
    for edges in graph.values():
        for neighbor, weight in edges:
            if not 0 <= weight < inf:
                raise ValueError("edge weights must be finite and non-negative")
            distances.setdefault(neighbor, inf)

    if start not in distances:
        raise ValueError("start must be a vertex in the graph")

    distances[start] = 0
    sequence = count()
    heap: list[tuple[int | Fraction, int, Vertex]] = [(0, next(sequence), start)]
    while heap:
        distance, _, vertex = heappop(heap)
        if distance != distances[vertex]:
            continue

        for neighbor, weight in graph.get(vertex, ()):
            edge_weight = Fraction(weight) if isinstance(weight, float) else weight
            new_distance = distance + edge_weight
            if new_distance < distances[neighbor]:
                distances[neighbor] = new_distance
                heappush(heap, (new_distance, next(sequence), neighbor))

    for vertex, distance in distances.items():
        if isinstance(distance, Fraction):
            if distance.denominator == 1:
                distances[vertex] = distance.numerator
            else:
                try:
                    distances[vertex] = float(distance)
                except OverflowError:
                    # Keep the exact fraction when it is too large for float.
                    pass
    return distances


if __name__ == "__main__":
    graph = {
        "A": [("B", 9), ("C", 2)],
        "B": [("D", 2)],
        "C": [("B", 1), ("D", 10)],
        "D": [("E", 0)],
        "X": [],
    }
    print(main(graph, "A"))
