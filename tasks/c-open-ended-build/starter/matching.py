"""Mentor-startup matching policies, with optional startup priorities.

Every policy solves the same problem: each startup either gets one of its
preferred mentors (rank 1 = first choice ... rank k) or stays unmatched, and no
mentor takes more startups than their monthly capacity. Policies differ only in
how outcomes are scored.

Policies
--------
  coverage      1. Match as many startups as possible.
                2. Then minimise the weighted sum of ranks (an unmatched
                   startup counts as rank k+1, so low-priority startups are
                   the ones left out).
  satisfaction  Maximise the weighted number of 1st choices, then of 2nd
                choices, then 3rd. May leave a startup out to do so.
  fairness      1. Fewest unmatched startups.
                2. Then the weighted number of unmatched (protects priority
                   startups from being the one left out).
                3. Then the fewest weighted 3rd choices, then 2nd choices.

Priorities
----------
A manager can give some startups a multiplier (default ladder for a priority
list: 2, 1.5, 1.25, 1.125, ...; everyone else is 1). A startup with
multiplier 2 counts as two startups in every *weighted* step above. The first
step of coverage and fairness ("how many are matched") is deliberately left
unweighted: a priority never causes an extra startup to go without a mentor.
It only decides who gets the better mentors, and who sits out when someone must.

How it is solved
----------------
Each lexicographic policy is encoded as one integer cost per (startup, outcome),
with tiers separated by powers of a large enough base. The problem is then
solved exactly as a min-cost flow:

    source -> startup (cap 1) -> preferred mentor -> sink (cap = monthly capacity)
                              \\-> "unmatched" ----------> sink

Python integers have arbitrary precision, so the result is exact at any size.
Multipliers are kept as Fractions and scaled to integers by their common
denominator.

Ties: when several matchings are equally good, startups earlier in
startups.json keep their mentor ahead of later ones.
"""
from __future__ import annotations

import heapq
import unicodedata
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from math import lcm
from typing import Callable

from loader import Mentor, Startup

POLICIES: dict[str, str] = {
    "coverage": "Match as many startups as possible, then minimise the (weighted) sum of ranks.",
    "satisfaction": "Maximise (weighted) first choices, then second, then third (may leave a startup out).",
    "fairness": "Fewest unmatched, then fewest (weighted) third choices, then second choices.",
}


# =========================================================================== results

@dataclass(frozen=True)
class Assignment:
    startup: Startup
    mentor: Mentor | None   # None = unmatched
    rank: int | None        # 1-based position in the startup's preference list
    multiplier: Fraction = Fraction(1)


@dataclass(frozen=True)
class MatchResult:
    policy: str
    assignments: tuple[Assignment, ...]
    num_preferences: int

    @property
    def matched(self) -> list[Assignment]:
        return [a for a in self.assignments if a.mentor is not None]

    @property
    def unmatched(self) -> list[Assignment]:
        return [a for a in self.assignments if a.mentor is None]

    @property
    def rank_counts(self) -> dict[int, int]:
        counts = Counter(a.rank for a in self.matched)
        return {r: counts.get(r, 0) for r in range(1, self.num_preferences + 1)}

    @property
    def total_rank(self) -> int:
        return sum(a.rank for a in self.matched)

    @property
    def worst_rank(self) -> int | None:
        return max((a.rank for a in self.matched), default=None)


# =========================================================================== priorities

def default_multipliers(count: int) -> list[Fraction]:
    """2, 1.5, 1.25, 1.125, ... for the 1st, 2nd, 3rd, 4th ... priority startup."""
    return [1 + Fraction(1, 2 ** p) for p in range(count)]


def _name_key(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", name).casefold().split())


def resolve_priorities(
    startups: list[Startup],
    priority: list[str],
    multipliers: list[Fraction] | None = None,
) -> dict[str, Fraction]:
    """Map a priority list (startup ids or names, most important first) to
    {startup_id: multiplier}. Raises ValueError on unknown, ambiguous or
    repeated entries, or on bad multipliers."""
    if multipliers is None:
        multipliers = default_multipliers(len(priority))
    elif len(multipliers) != len(priority):
        raise ValueError(
            f"Got {len(priority)} priority startup(s) but {len(multipliers)} multiplier(s); "
            "give one multiplier per priority startup."
        )
    if any(m <= 0 for m in multipliers):
        raise ValueError("Multipliers must be positive.")

    by_id = {s.id: s for s in startups}
    by_name: dict[str, list[Startup]] = {}
    for s in startups:
        by_name.setdefault(_name_key(s.name), []).append(s)

    result: dict[str, Fraction] = {}
    errors = []
    for entry, mult in zip(priority, multipliers):
        entry = entry.strip()
        if entry in by_id:
            s = by_id[entry]
        else:
            matches = by_name.get(_name_key(entry), [])
            if not matches:
                errors.append(f"unknown startup {entry!r}")
                continue
            if len(matches) > 1:
                ids = ", ".join(m.id for m in matches)
                errors.append(f"startup name {entry!r} is ambiguous ({ids}); use the id instead")
                continue
            s = matches[0]
        if s.id in result:
            errors.append(f"startup {entry!r} ({s.id}) appears more than once in the priority list")
            continue
        result[s.id] = Fraction(mult)
    if errors:
        raise ValueError("Invalid priority list: " + "; ".join(errors))
    return result


# =========================================================================== scoring

def _outcome_cost(policy: str, weights: list[int], k: int) -> Callable[[int, int | None], int]:
    """Return cost(startup_index, rank_or_None) as a non-negative integer.

    `weights` are the integer-scaled multipliers. Each weighted tier sums to at
    most S = sum(weights) < B, so tiers expressed as base-B digits never
    overflow into each other and the lexicographic order is exact.
    """
    S = sum(weights)
    B = S + 1

    if policy == "coverage":
        big = S * (k + 1) + 1  # exceeds any possible weighted rank total
        return lambda i, r: weights[i] * r if r else big + weights[i] * (k + 1)

    if policy == "satisfaction":
        # Reward W*B^(k-r) for rank r, 0 if unmatched; turned into a cost by
        # subtracting from the per-startup constant W*B^(k-1).
        top = B ** (k - 1)
        return lambda i, r: weights[i] * (top - B ** (k - r)) if r else weights[i] * top

    if policy == "fairness":
        # Digits, most significant first: #unmatched, W(unmatched), W(rank k), ..., W(rank 2).
        def cost(i: int, r: int | None) -> int:
            if r is None:
                return B ** k + weights[i] * B ** (k - 1)
            return 0 if r == 1 else weights[i] * B ** (r - 2)
        return cost

    raise ValueError(f"Unknown policy {policy!r}; choose from {sorted(POLICIES)}")


# =========================================================================== min-cost flow

class _MinCostFlow:
    """Successive shortest paths with Dijkstra + potentials. Exact on Python ints.
    Requires non-negative initial edge costs (ours are)."""

    def __init__(self, num_nodes: int):
        # edge = [to, residual_capacity, cost, index_of_reverse_edge]
        self.graph: list[list[list[int]]] = [[] for _ in range(num_nodes)]

    def add_edge(self, u: int, v: int, cap: int, cost: int) -> tuple[int, int]:
        self.graph[u].append([v, cap, cost, len(self.graph[v])])
        self.graph[v].append([u, 0, -cost, len(self.graph[u]) - 1])
        return u, len(self.graph[u]) - 1

    def residual(self, handle: tuple[int, int]) -> int:
        u, idx = handle
        return self.graph[u][idx][1]

    def run(self, s: int, t: int, max_flow: int) -> int:
        g, n = self.graph, len(self.graph)
        potential = [0] * n
        flow = 0
        while flow < max_flow:
            dist: list[int | None] = [None] * n
            prev: list[tuple[int, int] | None] = [None] * n
            dist[s] = 0
            heap = [(0, s)]
            while heap:
                d, u = heapq.heappop(heap)
                if d != dist[u]:
                    continue
                for idx, (v, cap, cost, _) in enumerate(g[u]):
                    if cap > 0:
                        nd = d + cost + potential[u] - potential[v]
                        if dist[v] is None or nd < dist[v]:
                            dist[v] = nd
                            prev[v] = (u, idx)
                            heapq.heappush(heap, (nd, v))
            if dist[t] is None:
                break
            for v in range(n):
                if dist[v] is not None:
                    potential[v] += dist[v]
            push, v = max_flow - flow, t
            while v != s:
                u, idx = prev[v]
                push = min(push, g[u][idx][1])
                v = u
            v = t
            while v != s:
                u, idx = prev[v]
                edge = g[u][idx]
                edge[1] -= push
                g[v][edge[3]][1] += push
                v = u
            flow += push
        return flow


# =========================================================================== entry point

def match(
    mentors: list[Mentor],
    startups: list[Startup],
    policy: str = "coverage",
    multipliers: dict[str, Fraction] | None = None,
) -> MatchResult:
    """Compute an optimal matching under `policy`.

    `multipliers` maps startup id -> priority multiplier (missing = 1);
    build it with resolve_priorities().
    """
    if policy not in POLICIES:
        raise ValueError(f"Unknown policy {policy!r}; choose from {sorted(POLICIES)}")
    n = len(startups)
    k = max((len(s.preferred_mentor_ids) for s in startups), default=0)
    if n == 0:
        return MatchResult(policy, (), k)

    multipliers = multipliers or {}
    mult = [Fraction(multipliers.get(s.id, 1)) for s in startups]
    denom = lcm(*(m.denominator for m in mult))
    weights = [int(m * denom) for m in mult]
    outcome_cost = _outcome_cost(policy, weights, k)

    # Tie-break: leaving out startup i adds (n - i), so earlier startups are the
    # most expensive to drop. All tie terms together are < tie_scale, so they
    # only ever decide between otherwise equally good matchings.
    tie_scale = n * (n + 1) // 2 + 1

    def cost(i: int, r: int | None) -> int:
        return outcome_cost(i, r) * tie_scale + (n - i if r is None else 0)

    # Nodes: 0 = source, 1..n = startups, n+1..n+m = mentors, n+m+1 = sink.
    mentor_node = {m.id: n + 1 + j for j, m in enumerate(mentors)}
    mentor_by_id = {m.id: m for m in mentors}
    source, sink = 0, n + len(mentors) + 1
    flow = _MinCostFlow(sink + 1)

    for m in mentors:
        if m.monthly_capacity > 0:
            flow.add_edge(mentor_node[m.id], sink, m.monthly_capacity, 0)

    choice_edges: list[list[tuple[tuple[int, int], str, int]]] = []
    for i, s in enumerate(startups):
        node = 1 + i
        flow.add_edge(source, node, 1, 0)
        edges = []
        for r, mid in enumerate(s.preferred_mentor_ids, start=1):
            if mentor_by_id[mid].monthly_capacity > 0:
                edges.append((flow.add_edge(node, mentor_node[mid], 1, cost(i, r)), mid, r))
        flow.add_edge(node, sink, 1, cost(i, None))  # "unmatched"
        choice_edges.append(edges)

    if flow.run(source, sink, n) != n:  # always feasible thanks to "unmatched"
        raise RuntimeError("Could not route every startup; this is a bug.")

    assignments = []
    for i, s in enumerate(startups):
        used = [(mid, r) for handle, mid, r in choice_edges[i] if flow.residual(handle) == 0]
        if used:
            mid, r = used[0]
            assignments.append(Assignment(s, mentor_by_id[mid], r, mult[i]))
        else:
            assignments.append(Assignment(s, None, None, mult[i]))
    return MatchResult(policy, tuple(assignments), k)