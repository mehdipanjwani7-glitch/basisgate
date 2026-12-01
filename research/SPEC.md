# BasisGate 0.1 compiler and release contract

## 1. Trusted inputs

An integrating application authenticates its tenant/principal, controls ingestion, and supplies complete dependency declarations. Sources are immutable UTF-8 evidence chunks identified by `(tenant, source_id, SHA256(content))`. A new content version retires the previous active version for that source ID. Readers are explicit principal grants or an explicit public `*` grant.

A claim contains immutable content and an explicit positive support expression. `all` denotes jointly required inputs; `any` denotes independent sufficient derivations of that same claim. Arbitrary source lists, empty gates, unversioned store references, unknown source versions, and negation are rejected. Import shorthand resolves source references to content digests inside one atomic batch.

The store is not permitted to infer independence from textual similarity. A trusted writer can provide incorrect support and thereby make an incorrect authorization policy. That writer and its provenance process are outside the compiler's trust boundary.

## 2. Objective

For a set of requested claims, form `F = ∧ support(claim)`. A candidate basis `S` is feasible exactly when every selected source version is currently available to the principal and evaluating `F` with precisely `S` true returns true.

The primary objective is `min Σ cost(s)` over distinct selected source variables. Secondary comparison uses source-content byte count, number of selected variables, and a deterministic bit-mask order. Internal claim-lifecycle guards have zero cost/byte size and are not exposed as source content. Their count can affect only secondary ties. Default external costs equal UTF-8 source-content bytes. Configured costs are policy/application weights, not an inferred monetary/privacy quantity.

All requested claims must be feasible. The compiler does not silently drop a denied claim or substitute another claim. Request/ranking selection belongs to the integrating retriever.

## 3. Representation and algorithm

`Plan` compiles source predicates and positive gates into a shared reduced ordered BDD. Node `(v, low, high)` tests one source variable; terminals represent false and true. Equal branches are eliminated and identical triples are shared. Memoized iterative Apply computes conjunction/disjunction without relying on Python recursion for long decision paths. Expression traversal itself is bounded by a depth limit.

Source order follows first occurrence in canonical expression-local traversal unless an explicit complete order is supplied. This is a heuristic, not a guarantee of small BDDs. Allocated-node, work-step, and variable budgets are checked and throw an explicit `CompileLimit`. No incomplete compilation can authorize context.

For each reachable node, the optimizer compares its low branch with its high branch plus that source's weight. If the source is unavailable, the high branch is inadmissible. Ordered paths test a variable at most once, so shared sources are charged once. By induction over the acyclic node order, selecting the smaller feasible child produces the exact minimum-cost satisfying assignment for the successfully compiled diagram. This is an algorithmic argument, not a machine-checked theorem or semantic proof of the supplied evidence.

A `PolicyView` caches these values. Changed availability/cost marks nodes with that variable dirty; a topological heap propagates changed minima to their parents. Node counts exclude fetching/comparing a complete availability snapshot. The SQLite adapter currently reloads metadata for all source variables relevant to the cached request, in bounded SQL batches.

## 4. Persistence and lineage

SQLite WAL transactions provide snapshot reads and serialized mutation commits. Tenant predicates occur in all storage lookups, and each tenant has its own ticket key. A bounded in-process cache keys plans by principal and exact claim IDs, content/support revisions, and lifecycle generations. Source availability is refreshed on every prepare operation.

Each claim version has an internal, opaque, zero-cost lifecycle guard. A removed/replaced claim retires that guard. Opaque summaries registered through `record_derivation` inherit every selected source and guard from the admitted context. Removing a parent can therefore invalidate a descendant even when the original external source bytes have not changed. Restoring an identical parent creates a new generation and does not resurrect an old descendant automatically.

Source and grant generations change on relevant state transitions. Revoke–regrant and retire–restore sequences cannot revive a ticket admitted under an older generation. Adding an unrelated grant does not invalidate an unchanged selected grant. A public grant and a personal grant are different selected authorities.

## 5. Context admission and ticket

`prepare(principal, ids, audience=...)` reads a consistent state, compiles/refreshes the joint plan, selects an authorized basis, fetches only its external evidence bodies, and enforces a hard serialized evidence-capsule byte cap. The capsule includes requested claim content and chosen evidence content/version IDs. Internal guards do not add source text to the capsule.

The ticket authenticates a canonical JSON payload with HMAC-SHA256. It binds tenant, principal, audience, capsule SHA-256, issue/expiry times, claim revisions/generations, source versions/generations, and exact selected grant identities/generations. It is authenticated to a trusted store, not publicly verifiable proof against an untrusted database operator. Database/key compromise is outside the guarantee.

## 6. Release

`release(principal, ticket, audience=..., context_sha256=...)` performs a new local read transaction. It verifies ticket authentication/scope/time, current claim identity, every exact selected source/grant generation, and the selected assignment against the stored support expressions with a separate tree interpreter. It rejects missing, retired, changed, or unauthorized material.

The caller must hash the actual evidence capsule supplied to the model. The CLI recomputes that hash from saved packet content. The digest does not cover unrelated model instructions or the answer. A new prepare may choose another current basis; an old ticket does not automatically rebind to another grant/source.

An accepted release is a local authorization decision at its database snapshot, not proof that external publication happened or that future revocation cannot occur. Operations overlapping a cut can linearize before that cut. Checks begun after a committed cut read the new state. A caller that publishes without consulting this boundary bypasses it.

## 7. Non-goals and failure outcomes

Semantic truth, source-independence inference, prompt-injection prevention, automatic model extraction, model unlearning, physical erasure, distributed quiescence, external action authorization, cryptographic anti-rollback under a hostile administrator, and production availability are not implemented.

- `NotAuthorized` / `StaleTicket`: no context/release grant.
- `CompileLimit`: indeterminate within the requested computational/size budget; no grant.
- Invalid policy/storage errors: no grant; no raw-context fallback.

## 8. Prior work

BDD representation/Apply follow established [Bryant](https://www.cs.cmu.edu/~bryant/pubdir/ieeetc86.pdf) ideas. AND/OR derivation semantics build on [provenance algebra](https://pierre.senellart.com/publications/senellart2019provenance.pdf). Exact selected support and revocation overlap with [root-scoped authorization research](https://borowiecki.dev/pdf/2609.21284). The project does not claim to invent these foundations or reproduce the latter's distributed protocol. [PRIOR_ART.md](PRIOR_ART.md) documents the narrower contribution and competing capabilities.
