"""Reproducible synthetic measurements, not customer or competitor measurements."""

import argparse
import hashlib
import json
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from basisgate import Plan, Ref, StaleTicket, Store, Weight, all_of, any_of


def ref(name):
    return Ref(name, hashlib.sha256(name.encode()).hexdigest())


def timed(fn):
    start = time.perf_counter()
    value = fn()
    return value, (time.perf_counter() - start) * 1000


def independent(expressions, available):
    selected = set()
    for expression in expressions:
        witness = Plan([expression]).solve(available)
        if witness is None:
            return None
        selected.update(witness.refs)
    return sum(available[r].cost for r in selected)


def bounded_pair_enumerator(pairs, limit=10000):
    # Exact distinct-support enumeration for this independent-pairs workload.
    # It deliberately stops rather than fabricating an answer after a budget hit.
    supports = [frozenset()]
    expanded = 0
    for pair in pairs:
        nxt = []
        for support in supports:
            for leaf in pair:
                expanded += 1
                if expanded > limit:
                    return {
                        "status": "budget_exhausted",
                        "expanded": expanded - 1,
                        "limit": limit,
                    }
                nxt.append(support | {leaf})
        supports = nxt
    return {
        "status": "complete",
        "supports": len(supports),
        "expanded": expanded,
        "limit": limit,
    }


def run(claim_count):
    pairs = [(ref(f"a{i}"), ref(f"b{i}")) for i in range(80)]
    expression = all_of(*(any_of(*pair) for pair in pairs))
    plan, compile_ms = timed(lambda: Plan([expression]))
    available = {r: Weight(1, 8) for pair in pairs for r in pair}
    view, initial_ms = timed(lambda: plan.view(available))
    witness = view.witness()
    assert witness.cost == 80 and plan.evaluate(witness.refs)
    selected = witness.refs[0]
    available[selected] = None
    updated, update_ms = timed(lambda: view.refresh(available))
    assert (
        updated.cost == 80
        and plan.evaluate(updated.refs)
        and selected not in updated.refs
    )
    position_updates = []
    available[selected] = Weight(1, 8)
    view.refresh(available)
    for position in (0, 40, 79):
        selected = view.witness().refs[position]
        available[selected] = None
        change, elapsed = timed(lambda: view.refresh(available))
        assert change.cost == 80 and selected not in change.refs
        position_updates.append(
            {
                "selected_source_position": position,
                "nodes_revisited": change.visited_nodes,
                "milliseconds": elapsed,
            }
        )
        available[selected] = Weight(1, 8)
        view.refresh(available)
    enumeration, enumeration_ms = timed(lambda: bounded_pair_enumerator(pairs))
    joint_expressions = []
    joint_available = {}
    for n in range(40):
        a, b, c = (ref(f"g{n}-{k}") for k in ["a", "b", "shared"])
        joint_expressions.extend([any_of(a, c), any_of(b, c)])
        joint_available.update({a: Weight(2, 20), b: Weight(2, 20), c: Weight(3, 30)})
    joint, joint_ms = timed(lambda: Plan(joint_expressions).solve(joint_available))
    separate, separate_ms = timed(
        lambda: independent(joint_expressions, joint_available)
    )
    assert joint.cost == 120 and separate == 160
    with (
        tempfile.TemporaryDirectory() as directory,
        Store(Path(directory) / "bench.db", tenant="synthetic-enterprise") as store,
    ):
        a = store.put_source(
            "private",
            "Synthetic private source used by repeatable fixture claims.",
            readers=["alice"],
            cost=2,
        )
        b = store.put_source(
            "public",
            "Synthetic independent public support for the same fixture claims.",
            readers=["*"],
            cost=3,
        )
        start = time.perf_counter()
        with store.batch():
            for n in range(claim_count):
                store.put_claim(
                    f"claim-{n}", f"Synthetic claim number {n}.", any_of(a, b)
                )
        import_seconds = time.perf_counter() - start
        ids = [f"claim-{n}" for n in range(min(64, claim_count))]
        cold, cold_ms = timed(lambda: store.prepare("alice", ids, audience="bench"))
        latencies = []
        for _ in range(30):
            _context, elapsed = timed(
                lambda: store.prepare("alice", ids, audience="bench")
            )
            latencies.append(elapsed)
        store.set_reader(a, "alice", False)
        try:
            store.release(
                "alice",
                cold.ticket,
                audience="bench",
                context_sha256=cold.context_sha256,
            )
        except StaleTicket:
            pass
        else:
            raise AssertionError("A revoked exact basis was released.")
        fresh, fresh_ms = timed(lambda: store.prepare("alice", ids, audience="bench"))
        assert [e["source"] for e in fresh.evidence] == ["public"]
        storage = {
            "claims": claim_count,
            "source_versions_including_lineage_guards": store.db.execute(
                "SELECT COUNT(*) FROM sources"
            ).fetchone()[0],
            "import_seconds": import_seconds,
            "requested_claims": len(ids),
            "cold_prepare_ms": cold_ms,
            "warm_prepare_p50_ms": statistics.median(latencies),
            "warm_prepare_p95_ms": sorted(latencies)[28],
            "after_revoke_prepare_ms": fresh_ms,
            "revoked_old_ticket": "blocked",
            "fresh_alternative": "public",
            "policy_nodes_revisited_after_revoke": fresh.stats[
                "policy_nodes_revisited"
            ],
            "sqlite_bytes": sum(
                p.stat().st_size for p in Path(directory).iterdir() if p.is_file()
            ),
        }
    return {
        "schema": 1,
        "workload": "synthetic; fixed construction, no model calls, no customer data",
        "engine_sha256": hashlib.sha256(
            b"".join(
                p.name.encode() + b"\0" + p.read_bytes()
                for p in sorted(
                    (Path(__file__).resolve().parents[1] / "basisgate").glob("*.py")
                )
            )
        ).hexdigest(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
        "factorized": {
            "pairs": 80,
            "minimal_support_sets": str(2**80),
            **plan.stats(),
            "compile_ms": compile_ms,
            "initial_optimize_ms": initial_ms,
            "source_revoke_update_ms": update_ms,
            "nodes_revisited": updated.visited_nodes,
            "witness_cost": updated.cost,
            "position_updates": position_updates,
            "enumerator": enumeration,
            "enumerator_ms": enumeration_ms,
        },
        "shared_basis": {
            "claims": 80,
            "independent_cost": separate,
            "joint_cost": joint.cost,
            "cost_reduction_percent": 100 * (separate - joint.cost) / separate,
            "joint_compile_and_optimize_ms": joint_ms,
            "independent_compile_and_optimize_ms": separate_ms,
        },
        "sqlite": storage,
        "limitations": [
            "No throughput/availability claim for production deployments.",
            "Exact optimization is conditional on successful bounded compilation; bad variable order can be exponential.",
            "The enumerator is a simple bounded baseline, not ProvSQL, ZMem or an implementation of the cited revocation paper.",
            "Incremental node counts exclude reading and comparing the source availability snapshot.",
            "Disclosure costs are configured fixture weights, not measured monetary or privacy risk.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--claims", type=int, default=100000)
    parser.add_argument("--out", default="benchmarks/results.json")
    args = parser.parse_args()
    if not 1 <= args.claims <= 100000:
        parser.error("--claims must be 1..100000")
    result = run(args.claims)
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
