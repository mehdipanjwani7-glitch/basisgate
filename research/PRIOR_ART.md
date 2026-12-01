# Prior art, problem selection, and limits on novelty claims

Research date: 1 December 2026. This is an engineering research record, not a patentability or freedom-to-operate opinion. Public-source research cannot establish that no other solution exists. No customer interviews or private competitor evaluations have been conducted.

## The two references

The [Y Combinator reel](https://www.instagram.com/reel/DfKdyVQBFmZ/) describes demand for AI where sensitive organisational data must remain on site. The [Supermemory interview excerpt](https://www.instagram.com/reel/DehiPCyA1zY/) illustrates a developer project becoming a business. We inspected the visible videos/captions in the user's browser. We did not independently verify its investment or valuation claims, and do not rely on those numbers.

On-premise deployment alone is not an innovation. Supermemory already [documents self-hosted and air-gapped options](https://supermemory.ai/security/). The target therefore needs to be a specific technical subsystem with an independently testable contract.

## Ideas rejected before implementation

| Candidate | Existing primary evidence | Why it was not selected as the contribution |
| --- | --- | --- |
| General AI memory and temporal context graphs | [Graphiti](https://www.getzep.com/platform/graphiti/), [Supermemory product](https://supermemory.ai/product/) | Persistent memory and retrieval already have substantial products. |
| A general memory-governance gateway | [ZMem](https://github.com/zerkerlabs/zmem), [Provem](https://github.com/BernhardJackiewicz/provem), [Persistent Memory](https://github.com/Musyg/persistent-memory) | Provenance, scoped recall, revocation, and receipts are established product features. |
| Lossless model-update compression | [Hugging Face delta weight sync](https://github.com/huggingface/blog/blob/main/delta-weight-sync.md), [Bigsmall](https://github.com/wpferrell/Bigsmall), [ZipLLM](https://arxiv.org/abs/2505.06252) | Sparse checkpoint updates, model-aware deduplication, and exact delta compression already exist. |
| Offline AI bundle packaging | [airgap-bundle](https://github.com/ziglicis/airgap-bundle) | Dependency closure, model bundling, and offline verification already have concrete implementations. |
| Agent spending caps | [Bridle](https://github.com/IgarzaTech/bridle), [budget conservation research](https://arxiv.org/abs/2610.00349) | Concurrent reservation and delegation-budget safety are active implementation/research areas. |

These are useful systems, not strawmen. BasisGate does not claim to replace their broader features.

## Foundations we explicitly build on

1. **Boolean decision diagrams are established mathematics.** [Bryant's graph-based Boolean-function algorithms](https://www.cs.cmu.edu/~bryant/pubdir/ieeetc86.pdf) supply the representation and Apply approach. BasisGate's BDD implementation is original code, not a new claim to that data structure. Exponential worst cases and variable-order sensitivity remain.
2. **Alternative versus joint provenance is established.** [Database provenance research](https://pierre.senellart.com/publications/senellart2019provenance.pdf) distinguishes independent derivations from inputs needed together. [ProvSQL](https://provsql.org/docs/user/semirings.html) already evaluates provenance with clearance and consent semantics. AND/OR labels alone are not new.
3. **Exact selected authority and revocation are established research topics.** [Zhu and Wang's root-scoped quiescence paper](https://borowiecki.dev/pdf/2609.21284) treats alternative/conjunctive support, exact witness selection, versioned cuts, and independent support. BasisGate does not implement its distributed provider-frontier protocol or claim its quiescence guarantees.
4. **Enterprise context governance is a current architecture concern.** [Lenovo's enterprise context reference architecture](https://lenovopress.lenovo.com/lp2551-enterprise-context-layer-for-ai-agents), updated November 2026, discusses identity-aware composition, provenance, and policy. This supports relevance of the problem; it does not establish willingness to buy BasisGate.

## Closest implementations inspected

### ZMem

Inspected README, policy code, and the `Store.revoke` implementation at [commit 84ffd2d](https://github.com/zerkerlabs/zmem/blob/84ffd2decff8479b6da9ccbe190c5a0c91fdf601/zerker_memory/store.py). The inspected revoke method changes the root and its descendants to a revoked state. That operation has different semantics from finding a fresh, independently supported context after a source grant is withdrawn. This is a narrow source-code observation, not an evaluation of the entire product or a vulnerability allegation. We did not execute its benchmarks.

### Provem

Inspected [README at commit c162543](https://github.com/BernhardJackiewicz/provem/blob/c162543623a722ec8c1d212f46d611678024113c/README.md). It already describes tenant isolation, consent/purpose controls, lineage-aware corroboration, short-lived views, release-time checks, and audit. **These are overlapping capabilities, not BasisGate inventions.** The reviewed documentation does not establish that it implements BasisGate's particular exact joint-cost BDD contract; absence from reviewed documentation is not proof of absence from its code or future releases.

### ProvSQL and root-scoped quiescence research

These are particularly important prior art, not merely background citations. Provenance evaluation and selected-witness preservation already have deeper theory than this prototype. BasisGate's first release concentrates on a compact application-facing compiler and executable integration contract. No comparative correctness or speed claim against these systems is made.

## The specific technical target

For an explicit set of immutable claims, a declared positive AND/OR dependency graph, current source-version permissions, and additive nonnegative evidence costs:

- Compile the conjunction of the requested claims' support into one shared ordered decision diagram.
- Find one **joint** authorized basis minimizing total cost of distinct selected evidence sources, with byte count and deterministic tie-breaks.
- Avoid materializing the potentially exponential set of sufficient bases.
- Refresh policy choices by propagating changed leaf availability/cost through affected diagram ancestors.
- Bind the actual context bytes, principal, tenant, audience, source generations, grant generations, and claim generations into a release ticket.
- Check that exact admitted basis again; a fresh query may choose another basis, while an old ticket never silently changes its authority.
- Preserve conservative lineage through opaque summaries, including parent-claim removal/replacement.

This combination is the engineering contribution being tested. It is **not evidence of a globally unprecedented invention**, semantic truth verification, or universal agent safety. A useful result can still build on established algorithms.

## Falsification and commercial gates

The algorithm must match an independently written exhaustive oracle on small cases. It must fail explicitly on resource exhaustion. Shared-basis cost must be compared with independent per-claim selection using identical evidence and costs. Timing must include slower outcomes and compilation cost. Revocation must survive process restart, regrant, and cached plans.

If a prospective buyer can satisfy this contract with their current policy/memory stack at lower integration cost, the commercial gap is absent for that buyer. Real demand and pricing require pilot evidence. See [COMMERCIAL.md](COMMERCIAL.md).
