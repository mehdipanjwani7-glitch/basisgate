# Commercial hypothesis and a falsifiable pilot

No paying customers, revenue, enterprise deployment, security certification, or customer-validated demand is claimed for this release. A functioning technical prototype is not a validated business. There is no guarantee that a project will earn money or attract investment.

## Candidate buyer and triggering problem

The initial buyer hypothesis is the platform/security engineering lead for an internal AI assistant used across teams with different document permissions. A useful pilot starts when that team has both (a) derived facts or summaries supported by multiple sources and (b) a requirement to handle access changes during long-running generation.

The concrete failure to reproduce is a source permission changing after context preparation, while the application still publishes an answer from the old context. A second failure is excessive exclusion: removing a source causes useful facts with independent approved evidence to disappear. A third is unnecessary exposure: each fact independently selects a different private source when one approved source would support the whole request.

The buyer must confirm these failures in their own stack. This has not yet happened.

## What the first paid engagement could deliver

A scoped integration pilot could map one existing retriever's stable fact/source IDs to BasisGate, connect current identity and source-version updates, add a release check at one output boundary, and evaluate the team's own regression cases. It should run entirely in their environment. The buyer's production authentication, encryption, incident response, permissions system, and authoritative source semantics remain theirs.

Commercial delivery could eventually include connector maintenance, integration support, deployment/backup operations, and agreed support response times. The open compiler should remain independently runnable. A defensible service would come from reliable integrations and operation, not claiming ownership of established BDD/provenance mathematics.

## Pilot acceptance criteria

| Measure | Candidate acceptance gate |
| --- | --- |
| Authorization | Every registered AND/OR dependency case matches the buyer's policy oracle. |
| Permission change | Every registered old-ticket case is denied after a committed relevant cut; unrelated changes do not invalidate valid tickets. |
| Preservation | Independently supported facts remain available on fresh requests where the buyer's declared support permits it. |
| Exposure | Compare distinct evidence bytes/configured costs against the buyer's current selection method at equal requested facts. |
| Latency | Measure cold/warm p50/p95 under the buyer's workload and topology, including source-state reads and release checks. |
| Integration | Count changes required to the retriever, ingestion path, identity mapping, and final response path. |
| Commercial | An identified budget owner agrees that the measured benefit justifies the integration/support cost. |

These gates are proposals for discovery, not commitments already received. No customer messages have been sent.

## Why this may fail commercially

Many applications store independent chunks and never need alternative/conjunctive derived support. Existing ACL filters or a mature governance layer may be enough. Security teams may reject a new enforcement component without an external review. SQLite and a loopback integration example do not satisfy a distributed high-availability deployment. Trusted provenance ingestion may be more expensive than the benefit. Sales cycles for restricted environments can be long.

A rational next commercial step is one real design-partner pilot with a narrow acceptance contract. Do not interpret GitHub stars or synthetic timing as buyer validation. Pricing should be based on an actual buyer's scope and measured value; no price or revenue forecast is asserted here.
