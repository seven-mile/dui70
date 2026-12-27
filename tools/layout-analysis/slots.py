"""Infer interface order from independent observations, retaining ICF aliases."""


def matching(edges, forbidden=None):
    """One perfect matching, or None. Never use its tie-breaking as evidence."""
    owners = {}

    def augment(method, seen):
        for slot in sorted(edges[method]):
            if slot in seen or (method, slot) == forbidden:
                continue
            seen.add(slot)
            if slot not in owners or augment(owners[slot], seen):
                owners[slot] = method
                return True
        return False

    if all(augment(m, set()) for m in edges):
        return {m: i for i, m in owners.items()}


def solve(methods, tables, calls):
    """Each table maps method names to targets in its own address space.
    Calls directly constrain a method to a slot. The inventory is a hypothesis.
    """
    size = len(methods)
    edges = {m: set(range(size)) for m in methods}
    if not size or len(edges) != size:
        raise ValueError("expected distinct method names")
    for table in tables:
        if len(table["slots"]) != size:
            raise ValueError("unexpected interface width")
        for m, target in table["implementations"].items():
            edges[m] &= {i for i, ptr in enumerate(table["slots"]) if ptr == target}
    for call in calls:
        edges[call["method"]] &= {call["slot"]}

    candidates = {m: sorted(row) for m, row in edges.items()}
    first = matching(edges)
    if first is None:
        return dict(status="conflict", candidates=candidates)
    # A second solution must omit at least one edge of the first. This avoids
    # enumerating permutations even when many methods share an empty body.
    for edge in first.items():
        other = matching(edges, edge)
        if other:
            return dict(status="ambiguous", candidates=candidates, examples=[first, other])
    return dict(status="unique", candidates=candidates, order=sorted(first, key=first.get))
