"""PEx workflow dependency validation."""

from collections import defaultdict, deque


def topological_order(nodes, edges):
    outgoing = defaultdict(list)
    indegree = {node: 0 for node in nodes}

    for source, target in edges:
        if source not in indegree or target not in indegree:
            raise ValueError(
                f"Unknown workflow node: {source} -> {target}"
            )

        outgoing[source].append(target)
        indegree[target] += 1

    queue = deque(
        node for node in nodes if indegree[node] == 0
    )

    result = []

    while queue:
        node = queue.popleft()
        result.append(node)

        for target in outgoing[node]:
            indegree[target] -= 1

            if indegree[target] == 0:
                queue.append(target)

    if len(result) != len(nodes):
        raise ValueError("Workflow contains a dependency cycle.")

    return result
