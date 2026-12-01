"""Reduced ordered decision diagrams with exact joint evidence optimization.

BDD structure and Apply follow established Boolean-function algorithms. The
application contract here is shared-source context admission, not semantic truth.
No minimal-support antichain is materialized on this execution path.
"""

from __future__ import annotations

import heapq
from collections.abc import Mapping
from dataclasses import dataclass

from .errors import CompileLimit, InvalidPolicy
from .expr import Expr, Ref, parse


@dataclass(frozen=True)
class Limits:
    nodes: int = 100_000
    operations: int = 2_000_000
    variables: int = 2048

    def __post_init__(self):
        for value in (self.nodes, self.operations, self.variables):
            if type(value) is not int or value < 1:
                raise InvalidPolicy("Compiler limits must be positive integers.")
        if (
            self.nodes > 1_000_000
            or self.operations > 20_000_000
            or self.variables > 4096
        ):
            raise InvalidPolicy("Compiler limits exceed the supported maximum.")


@dataclass(frozen=True)
class Weight:
    cost: int
    size: int = 0

    def __post_init__(self):
        if any(
            type(v) is not int or v < 0 or v > 1_000_000_000
            for v in (self.cost, self.size)
        ):
            raise InvalidPolicy(
                "Evidence cost/size must be nonnegative bounded integers."
            )


@dataclass(frozen=True)
class Witness:
    refs: tuple[Ref, ...]
    cost: int
    evidence_bytes: int
    visited_nodes: int


class _BDD:
    def __init__(self, limits):
        self.limits = limits
        self.nodes: list[tuple[int, int, int] | None] = [None, None]
        self.unique = {}
        self.cache = {}
        self.operations = 0

    def mk(self, variable, low, high):
        if low == high:
            return low
        key = (variable, low, high)
        if key in self.unique:
            return self.unique[key]
        if len(self.nodes) - 2 >= self.limits.nodes:
            raise CompileLimit("BDD node budget exhausted; no context was authorized.")
        if any(child > 1 and self.nodes[child][0] <= variable for child in (low, high)):
            raise RuntimeError("Internal BDD ordering invariant violated.")
        node = len(self.nodes)
        self.nodes.append(key)
        self.unique[key] = node
        return node

    def _known(self, op, a, b):
        if a > b:
            a, b = b, a
        if a == b:
            return a
        if op == "all":
            if a == 0:
                return 0
            if a == 1:
                return b
        else:
            if a == 0:
                return b
            if a == 1:
                return 1
        return self.cache.get((op, a, b))

    def apply(self, op, a, b):
        """Iterative Apply avoids Python recursion limits on long evidence chains."""
        a, b = sorted((a, b))
        work = [(a, b, False)]
        while work:
            u, v, finish = work.pop()
            self.operations += 1
            if self.operations > self.limits.operations:
                raise CompileLimit(
                    "BDD operation budget exhausted; no context was authorized."
                )
            if self._known(op, u, v) is not None:
                continue
            variable = min(self.nodes[u][0], self.nodes[v][0])
            ul, uh = self.nodes[u][1:] if self.nodes[u][0] == variable else (u, u)
            vl, vh = self.nodes[v][1:] if self.nodes[v][0] == variable else (v, v)
            low, high = tuple(sorted((ul, vl))), tuple(sorted((uh, vh)))
            if not finish:
                work.append((u, v, True))
                for pair in (high, low):
                    if self._known(op, *pair) is None:
                        work.append((*pair, False))
            else:
                left, right = self._known(op, *low), self._known(op, *high)
                if left is None or right is None:
                    raise RuntimeError("Internal BDD Apply invariant violated.")
                self.cache[(op, u, v)] = self.mk(variable, left, right)
        return self._known(op, a, b)


class Plan:
    def __init__(self, expressions, *, limits=None, variable_order=None):
        expressions = tuple(expressions)
        if not expressions or len(expressions) > 1024:
            raise InvalidPolicy("A plan needs 1–1024 evidence expressions.")
        # Validate even programmatically constructed dataclasses, not only JSON imports.
        self.expressions = tuple(
            parse(e.data()) if isinstance(e, Expr) else parse(e) for e in expressions
        )
        self.limits = limits or Limits()
        seen = dict.fromkeys(ref for expr in self.expressions for ref in expr.refs())
        if len(seen) > self.limits.variables:
            raise CompileLimit(
                "Source-variable budget exhausted; no context was authorized."
            )
        if variable_order is not None:
            order = tuple(variable_order)
            if len(order) != len(seen) or set(order) != set(seen):
                raise InvalidPolicy(
                    "Variable order must contain every distinct source exactly once."
                )
        else:
            order = tuple(seen)
        self.refs = order
        index = {ref: n for n, ref in enumerate(order)}
        self.bdd = _BDD(self.limits)
        memo = {}

        def compile_expr(expr):
            if expr in memo:
                return memo[expr]
            if expr.kind == "source":
                result = self.bdd.mk(index[expr.ref], 0, 1)
            else:
                result = 1 if expr.kind == "all" else 0
                for child in expr.children:
                    result = self.bdd.apply(expr.kind, result, compile_expr(child))
            memo[expr] = result
            return result

        root = 1
        self.claim_roots = tuple(compile_expr(e) for e in self.expressions)
        for node in self.claim_roots:
            root = self.bdd.apply("all", root, node)
        self.root = root
        reachable, stack = set(), [root]
        while stack:
            node = stack.pop()
            if node <= 1 or node in reachable:
                continue
            reachable.add(node)
            stack.extend(self.bdd.nodes[node][1:])
        self.reachable = tuple(sorted(reachable))
        self.parents = {node: [] for node in self.reachable}
        self.by_variable = [[] for _ in order]
        for node in self.reachable:
            var, low, high = self.bdd.nodes[node]
            self.by_variable[var].append(node)
            for child in {low, high}:
                if child > 1:
                    self.parents[child].append(node)

    def evaluate(self, selected) -> bool:
        """Evaluate an exact selected-source assignment, independent of optimizer state."""
        chosen = set(selected)
        node = self.root
        while node > 1:
            variable, low, high = self.bdd.nodes[node]
            node = high if self.refs[variable] in chosen else low
        return node == 1

    def view(self, availability: Mapping[Ref, Weight | None]):
        return PolicyView(self, availability)

    def solve(self, availability):
        return self.view(availability).witness()

    def stats(self):
        return {
            "source_variables": len(self.refs),
            "reachable_bdd_nodes": len(self.reachable),
            "allocated_bdd_nodes": len(self.bdd.nodes) - 2,
            "apply_operations": self.bdd.operations,
        }


class PolicyView:
    """One principal's minimum witness. Refresh only re-evaluates affected ancestors.

    Refresh accepts a complete availability snapshot; fetching that snapshot is a
    separate cost. This does not turn the storage read into a constant-time read.
    """

    def __init__(self, plan: Plan, availability):
        self.plan = plan
        self.weights = [None] * len(plan.refs)
        self.values = [None] * len(plan.bdd.nodes)
        self.values[1] = (0, 0, 0, 0)  # cost, bytes, count, selected-source mask
        self.visited = 0
        self.refresh(availability, initial=True)

    def _value(self, node):
        variable, low, high = self.plan.bdd.nodes[node]
        lower = self.values[low]
        weight, higher = self.weights[variable], self.values[high]
        if weight is not None and higher is not None:
            higher = (
                higher[0] + weight.cost,
                higher[1] + weight.size,
                higher[2] + 1,
                higher[3] | (1 << variable),
            )
        else:
            higher = None
        return (
            higher if lower is None else lower if higher is None else min(lower, higher)
        )

    def refresh(self, availability, *, initial=False):
        proposed = [availability.get(ref) for ref in self.plan.refs]
        if any(w is not None and not isinstance(w, Weight) for w in proposed):
            raise InvalidPolicy(
                "Availability entries must be Weight or None; missing sources are denied."
            )
        changed = []
        for var, weight in enumerate(proposed):
            if initial or self.weights[var] != weight:
                changed.append(var)
            self.weights[var] = weight
        if initial:
            queue = list(self.plan.reachable)
        else:
            queue = list({n for var in changed for n in self.plan.by_variable[var]})
        heapq.heapify(queue)
        pending = set(queue)
        self.visited = 0
        while queue:
            node = heapq.heappop(queue)
            pending.remove(node)
            self.visited += 1
            result = self._value(node)
            if initial or self.values[node] != result:
                self.values[node] = result
                for parent in self.plan.parents[node]:
                    if parent not in pending:
                        heapq.heappush(queue, parent)
                        pending.add(parent)
        return self.witness()

    def witness(self):
        result = self.values[self.plan.root]
        if result is None:
            return None
        cost, size, _, mask = result
        refs = tuple(ref for n, ref in enumerate(self.plan.refs) if mask & (1 << n))
        return Witness(refs, cost, size, self.visited)
