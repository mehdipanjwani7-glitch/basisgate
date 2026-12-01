import hashlib
import itertools
import random
import unittest

from basisgate import (
    CompileLimit,
    InvalidPolicy,
    Limits,
    Plan,
    Ref,
    Weight,
    all_of,
    any_of,
    parse,
)
from basisgate.expr import Expr


def ref(name):
    return Ref(name, hashlib.sha256(name.encode()).hexdigest())


def truth(expr, selected):
    # Deliberately independent interpreter: it has no access to BDD nodes or Apply.
    data = expr.data()

    def run(node):
        if "source" in node:
            return Ref(node["source"], node["version"]) in selected
        key = next(iter(node))
        values = [run(c) for c in node[key]]
        return all(values) if key == "all" else any(values)

    return run(data)


def brute(expressions, refs, availability):
    best = None
    for bits in itertools.product((0, 1), repeat=len(refs)):
        chosen = {r for r, bit in zip(refs, bits) if bit}
        if any(availability.get(r) is None for r in chosen):
            continue
        if not all(truth(e, chosen) for e in expressions):
            continue
        score = (
            sum(availability[r].cost for r in chosen),
            sum(availability[r].size for r in chosen),
            len(chosen),
            sum(bit << n for n, bit in enumerate(bits)),
        )
        if best is None or score < best[0]:
            best = score, chosen
    return best


class CircuitTests(unittest.TestCase):
    def test_global_shared_basis_beats_independent_choices(self):
        a, b, common = map(ref, ["a", "b", "common"])
        availability = {a: Weight(2, 20), b: Weight(2, 20), common: Weight(3, 30)}
        expressions = [any_of(a, common), any_of(b, common)]
        independent = [Plan([e]).solve(availability) for e in expressions]
        self.assertEqual(sum(w.cost for w in independent), 4)
        joint = Plan(expressions).solve(availability)
        self.assertEqual(joint.refs, (common,))
        self.assertEqual(joint.cost, 3)

    def test_boolean_semantics_against_every_assignment(self):
        rng = random.Random(8021)
        refs = [ref(f"s{i}") for i in range(6)]

        def expression(depth):
            if not depth or rng.random() < 0.3:
                return all_of(rng.choice(refs))
            gate = all_of if rng.randrange(2) else any_of
            return gate(*(expression(depth - 1) for _ in range(rng.randint(2, 3))))

        for _ in range(120):
            expressions = [expression(3), expression(2)]
            plan = Plan(expressions)
            for bits in itertools.product((0, 1), repeat=len(refs)):
                chosen = {r for r, bit in zip(refs, bits) if bit}
                self.assertEqual(
                    plan.evaluate(chosen), all(truth(e, chosen) for e in expressions)
                )

    def test_minimum_cost_against_exhaustive_oracle(self):
        rng = random.Random(4019)
        refs = [ref(f"s{i}") for i in range(8)]

        def expression(depth):
            if not depth or rng.random() < 0.4:
                return all_of(rng.choice(refs))
            return (all_of if rng.randrange(2) else any_of)(
                *(expression(depth - 1) for _ in range(rng.randint(2, 3)))
            )

        for _ in range(240):
            expressions = [expression(3) for _ in range(rng.randint(1, 4))]
            availability = {
                r: None
                if rng.random() < 0.2
                else Weight(rng.randrange(8), rng.randrange(20))
                for r in refs
            }
            plan = Plan(expressions)
            expected = brute(expressions, plan.refs, availability)
            actual = plan.solve(availability)
            if expected is None:
                self.assertIsNone(actual)
            else:
                self.assertEqual(
                    (actual.cost, actual.evidence_bytes, set(actual.refs)),
                    (expected[0][0], expected[0][1], expected[1]),
                )

    def test_incremental_policy_and_cost_changes_match_full_recomputation(self):
        rng = random.Random(732)
        refs = [ref(f"s{i}") for i in range(12)]
        plan = Plan([all_of(*(any_of(refs[i], refs[i + 1]) for i in range(0, 12, 2)))])
        availability = {r: Weight(3, 10) for r in refs}
        view = plan.view(availability)
        for _ in range(400):
            changed = rng.choice(refs)
            availability[changed] = (
                None if rng.randrange(3) == 0 else Weight(rng.randrange(8), 10)
            )
            actual = view.refresh(availability)
            expected = plan.solve(availability)
            self.assertEqual(
                None if actual is None else (actual.cost, actual.refs),
                None if expected is None else (expected.cost, expected.refs),
            )
        view.refresh(availability)
        self.assertEqual(view.visited, 0)

    def test_factorized_eighty_pairs_do_not_enumerate_two_to_eighty_supports(self):
        pairs = [(ref(f"a{i}"), ref(f"b{i}")) for i in range(80)]
        plan = Plan([all_of(*(any_of(*pair) for pair in pairs))])
        witness = plan.solve({r: Weight(1) for pair in pairs for r in pair})
        self.assertEqual(witness.cost, 80)
        self.assertEqual(len(witness.refs), 80)
        self.assertLessEqual(plan.stats()["reachable_bdd_nodes"], 160)
        self.assertTrue(plan.evaluate(witness.refs))

    def test_bad_variable_order_stays_an_explicit_budget_error(self):
        pairs = [(ref(f"a{i}"), ref(f"b{i}")) for i in range(24)]
        expression = any_of(*(all_of(*pair) for pair in pairs))
        bad_order = [a for a, _ in pairs] + [b for _, b in pairs]
        with self.assertRaises(CompileLimit):
            Plan(
                [expression],
                limits=Limits(nodes=500, operations=50_000),
                variable_order=bad_order,
            )
        with self.assertRaises(CompileLimit):
            Plan([expression], limits=Limits(operations=1))

    def test_explicit_typed_gates_and_authority_versions_are_required(self):
        for bad in [
            {},
            {"sources": ["x"]},
            {"all": []},
            {"any": []},
            {"all": [True]},
            {"source": "x", "version": "unversioned"},
            {"all": [], "any": []},
        ]:
            with self.assertRaises(InvalidPolicy):
                parse(bad)
        with self.assertRaises(InvalidPolicy):
            Expr("all")
        with self.assertRaises(InvalidPolicy):
            Plan([all_of(ref("a"))], variable_order=[])

    def test_missing_sources_are_denied_and_invalid_refresh_is_atomic(self):
        a, b = map(ref, ["a", "b"])
        plan = Plan([all_of(a, b)])
        view = plan.view({a: Weight(1), b: Weight(2)})
        with self.assertRaises(InvalidPolicy):
            view.refresh({a: None, b: True})
        self.assertEqual(view.witness().cost, 3)
        self.assertIsNone(view.refresh({a: Weight(1)}))


if __name__ == "__main__":
    unittest.main()
