# Contributing

Contributions should improve a specific, reproducible compiler/integration contract. Useful research directions include better source ordering, shared-plan reuse, independent solver comparisons, external identity/ACL adapters with explicit freshness guarantees, and memory/store adapters that retain correct provenance.

Before extending behavior, read research/SPEC.md and research/PRIOR_ART.md. Do not add novel-sounding wrappers without checking existing work. Do not claim that provenance establishes semantic truth, or that this release implements model unlearning, secure erasure, compliance, distributed quiescence, or production availability.

Engine changes need a counterexample and a check against the separate exhaustive/tree oracles. Avoid tests that merely repeat the implementation. Authorization changes need denied, current, stale, restart, and isolation cases. Preserve explicit indeterminate failures and the absence of raw fallback.

Run:

```sh
python -m unittest discover -s tests -v
uvx ruff@0.17.6 check basisgate tests benchmarks examples scripts
uvx ruff@0.17.6 format --check basisgate tests benchmarks examples scripts
python scripts/build_docs.py
```

Benchmarks must report workload, machine, compilation cost, adverse cases and scope. Do not fabricate users, revenue, novelty, performance, audits or endorsements. Synthetic benchmark output belongs in benchmarks/, never a customer's context or database. Generated docs assets should be committed with their source/data.
