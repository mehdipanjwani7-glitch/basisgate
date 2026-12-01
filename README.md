<p align="center"><img src="docs/mark.svg" width="60" alt="BasisGate"></p>

# BasisGate

**Compile the smallest-cost authorised evidence basis for an AI context. Recheck that exact basis before releasing an answer.**

[Technical lab](https://mehdipanjwani7-glitch.github.io/basisgate/) · [Specification](research/SPEC.md) · [Prior-art review](research/PRIOR_ART.md) · [Measured results](benchmarks/results.json) · [Commercial hypothesis](research/COMMERCIAL.md)

BasisGate is an experimental Python compiler and local persistence layer for enterprise AI applications that combine facts from differently permissioned sources. It implements **joint evidence optimisation, explicit AND/OR provenance, incremental policy evaluation, and version-bound context release**. The runtime has no external dependencies or model API calls.

This is a developer preview, with synthetic evaluation and executable integration tests. No production deployment, external security audit, paying customer, or unprecedented-invention claim is made. See the [prior-art review](research/PRIOR_ART.md): provenance, BDDs, scoped memory, and revocation already have important predecessors.

## The problem

An internal assistant prepares an answer from a contract, an order, and a published handbook. While generation runs, a source permission changes. The application needs to know whether its **actual admitted context** is still authorised. It also needs to preserve facts that have independent approved evidence.

Source lists are insufficiently precise:

- `contract AND active_order` means both are required. One readable input is not enough.
- `private_note OR published_handbook` means either independently supports the **same immutable claim**. Withdrawing one source need not remove the claim from fresh requests.
- Two requested claims can share evidence. Selecting each claim's cheapest source independently can expose more total evidence than selecting their support jointly.

BasisGate compiles those declared relationships and applies current version/permission state. A trusted ingestion pipeline must supply correct dependencies; an LLM cannot safely invent its own public support or declare a mixed summary independent of sensitive inputs.

## One concrete improvement

For two claims, the fixture supplies a private delivery note costing 2, a private returns note costing 2, and a single handbook costing 3 that independently supports both claims.

| Selection | Evidence | Total configured cost |
| --- | --- | --- |
| Per-claim selection | Delivery note + returns note | 4 |
| Joint BasisGate selection | Handbook once | 3 |

The weights are declared fixture costs, **not measured financial savings or a calibrated privacy score**. Default source cost is its UTF-8 content length; applications can supply their own nonnegative weights.

If the selected handbook grant is withdrawn, the old ticket is denied. A **new** Alice request can select the two private notes. Bob, who cannot read those notes, receives no context. The old ticket never silently substitutes new authority.

## Run the real example

Python **3.11+**. From a clone, no installation is needed:

```sh
git clone https://github.com/mehdipanjwani7-glitch/basisgate.git
cd basisgate
PYTHONPATH=. python examples/shared_evidence.py
```

```text
Joint cost: 3 — evidence: ['published-handbook']
Release: {'authorized': True, ...}
Old context blocked: A selected source or exact grant changed after context admission.
Fresh independent basis: ['shipping-note', 'returns-note'] cost: 4
```

CLI workflow:

```sh
python -m basisgate --db demo.db ingest examples/company.json
python -m basisgate --db demo.db prepare delivery returns \
  --principal alice --audience chat-1 > packet.json
python -m basisgate --db demo.db release packet.json \
  --principal alice --audience chat-1
```

`grant`, `retire`, and `ingest --replace` explicitly change local authoritative state. CLI principal/tenant arguments are for trusted application operators. They are not authentication for an untrusted network client. Packet exports contain source text and an authenticated ticket; keep them private.

The package is not published to PyPI. Clone it or install the wheel from [Releases](https://github.com/mehdipanjwani7-glitch/basisgate/releases).

## SDK integration

```python
from basisgate import Store, all_of, any_of

with Store("company.db", tenant="acme") as gate:
    contract = gate.put_source(
        "contract", "The approved contract text…", readers=["alice"]
    )
    handbook = gate.put_source(
        "handbook", "The independently sufficient published evidence…", readers=["*"]
    )
    gate.put_claim(
        "delivery", "Delivery takes two working days.",
        any_of(contract, handbook),
    )

    packet = gate.prepare("alice", ["delivery"], audience="chat-1")
    actual_context = packet.render()
    # Pass actual_context to your local model as untrusted evidence data.
    # After generation, and before your application publishes its answer:
    gate.release(
        "alice", packet.ticket,
        audience="chat-1", context_sha256=packet.context_sha256,
    )
```

The snippet illustrates API wiring, not evidence that either placeholder source actually entails the claim. In production, ingest real source versions and reviewed/extracted dependencies. Your identity middleware supplies the authenticated principal and tenant, your retriever supplies claim IDs, and your output boundary must enforce the release decision. The library does not authenticate people, call a model, or publish the answer itself.

For an opaque generated summary, `record_derivation()` conservatively inherits **all** selected source versions and parent-claim lifecycle guards. Removing/replacing a parent claim therefore blocks its descendants. An administrator can explicitly register independent support for the same claim; model output alone must not gain that authority.

## The compiler

For requested claim supports `f₁ … fₙ`, solve the conjunction `F = f₁ AND … AND fₙ` under current source availability. Minimise the additive cost of the **distinct selected sources**, not a sum that charges shared evidence once per claim.

1. Canonicalise explicit positive AND/OR expressions and content-version references.
2. Compile a shared reduced ordered binary decision diagram (ROBDD), with hash-consing and memoised iterative Apply.
3. Compute the minimum-cost satisfying path with dynamic programming. Unavailable source branches are excluded. Byte count and deterministic secondary tie-breaks resolve equal-cost choices.
4. On a permission/cost change, re-evaluate affected nodes and ancestors. Reading/comparing the availability snapshot remains a separate cost.
5. Prepare a context capsule and HMAC-authenticated ticket binding its exact bytes, principal, tenant, audience, selected source/grant generations, and claim generations.
6. Recheck the exact chosen basis at release using an independent tree evaluator and current SQLite state.

BDD algorithms and provenance algebra are established work; [SPEC.md](research/SPEC.md) explains the contract and attribution. BDD growth can be exponential. Default limits are 100,000 allocated nodes, 2,000,000 Apply work steps, and 2,048 variables per plan. Exhaustion raises `CompileLimit`; **there is no raw-context fallback or approximate authorization grant**. Default source ordering groups expression-local alternatives, but no variable-order heuristic eliminates worst cases.

## Results you can reproduce

```sh
python -m unittest discover -s tests -v
python benchmarks/run.py --claims 100000 --out /tmp/basisgate-results.json
```

The [committed result](benchmarks/results.json) records the machine, Python version, workload, and limitations. The generated [technical lab](https://mehdipanjwani7-glitch.github.io/basisgate/) reads that result.

- **Factorisation:** one constructed expression has `2^80` minimal sufficient bases. Its final BDD has **160 reachable nodes**, with **6,560 allocated nodes during compilation**. A bounded, simple support enumerator stops at its 10,000-expansion limit. This is not a speed/correctness comparison against ProvSQL, ZMem, Provem, or the cited revocation protocol.
- **Shared evidence:** 80 constructed claims use cost 120 jointly versus 160 with independent per-claim optimisation: **25% lower configured evidence cost**. Joint initial compilation is slower in this workload. Both timings are retained.
- **Storage:** the test imports **100,000 synthetic claims**, then requests 64 known claim IDs sharing two possible external sources. It reports cold, warm p50/p95, and post-revocation timings. This is an indexed local context-preparation test, not a search over 100,000 documents, model latency, distributed throughput, or a production SLA.
- **Correctness:** an independently written exhaustive subset oracle checks exact minimum choices, and a separate interpreter checks Boolean semantics. Mutation tests compare incremental and fresh optimisation. Integration tests exercise actual HTTP requests, authenticated identity binding, stale packets, process restart, summary lineage, and source/claim remove–recreate cases.

## Local HTTP integration example

```sh
mkdir -p .local
python -m basisgate --db .local/company.db ingest examples/company.json
python -m basisgate make-tokens .local/tokens.json --principal alice
python -m basisgate --db .local/company.db serve --tokens .local/tokens.json
# http://127.0.0.1:4190
```

The generated 0600 token file maps reader tokens to server-owned identities and has a separate admin token. It is never printed. The example server accepts `POST /v1/context`, `/v1/release`, `/v1/grant`, and `/v1/retire`; see [HTTP.md](research/HTTP.md). Reader requests cannot supply an alternate principal or tenant.

**This loopback `http.server` example is not a production web server.** Integrate the SDK into your production authentication, transport, concurrency limits, secrets management, observability, and deployment stack. No Docker/Kubernetes/identity-provider connector or distributed HA claim is made in this release.

## Boundaries that matter

- Dependencies are trusted declarations, not a proof that natural-language evidence is true or independently sufficient. Use AND for mixed/opaque input. Public alternatives require a trusted ingestion decision.
- Only positive AND/OR support is implemented. Negation, quorum rules, confidence aggregation, source independence inference, and automatically extracted semantic equivalence are outside the contract.
- Source/grant state in this SQLite store is authoritative for the provided checks. External permissions must be connected with a trustworthy, complete update path; unsynchronised ACL changes are not detected magically.
- A release check is a local transaction decision. It cannot retract text already delivered, erase model parameters, police an unintegrated output path, or atomically control a remote provider/network. It does not validate the model's answer or authorize a business action.
- Context tickets bind the evidence capsule, not unrelated system prompts or the generated answer. They are reusable within their lifetime while their exact authority remains current; they are not payment/idempotency tokens.
- Retirement prevents future admission; old source bytes are retained. This is not secure erasure or a compliance certificate. SQLite backups, malicious database rollback, operator compromise, and global replica consistency need separate controls.
- Hard byte limits refuse an oversized selected context. With custom non-byte costs, the compiler does not search for a higher-cost alternative merely to fit a smaller byte budget.

See [SECURITY.md](SECURITY.md) for the full threat boundary and [research/COMMERCIAL.md](research/COMMERCIAL.md) for the unvalidated buyer/pilot hypothesis.

## Development and license

```sh
python -m unittest discover -s tests -v
uvx ruff@0.17.6 check basisgate tests benchmarks examples scripts
uvx ruff@0.17.6 format --check basisgate tests benchmarks examples scripts
uv build
```

[CONTRIBUTING.md](CONTRIBUTING.md) describes useful extensions and the evidence expected for them. MIT © Muhammad Mehdi. No external runtime dependencies, telemetry, cloud account, or model key.
