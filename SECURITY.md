# Security boundary

BasisGate 0.1 is an experimental local compiler/store and integration example. It has not undergone an external security audit. Its finite tests and synthetic measurements do not certify a production deployment.

## What the code enforces

Given trusted source/version/dependency declarations and current local grants, context is admitted only when every requested claim has sufficient currently authorized evidence. AND and OR have distinct meanings. A release ticket is bound to the exact selected source/grant/claim generations, tenant, principal, audience and evidence-capsule bytes. Revoked/regranted authority and removed/recreated claim versions cannot revive old tickets. An independent expression interpreter checks the selected basis during release.

The provided tests cover tenant/principal substitution, packet mutation, source and claim lifecycle, summary lineage, expiry, malformed/tampered tickets, persisted revocation across processes, real HTTP grant cuts, and hard compiler limits. A budget failure never grants raw context.

## Trusted components and limits

- The integrating app authenticates identity, selects the tenant, controls ingestion and enforces the release decision. CLI principal arguments are not network authentication. Untrusted model output must not author its own provenance/ACLs.
- Declared independent support is a trusted assertion, not verified natural-language entailment. Opaque mixed summaries inherit all selected inputs. The compiler does not detect prompt injection or factual errors.
- The SQLite store's source/grant state must be current. External identity/ACL systems need a complete, ordered integration path. [SpiceDB's consistency documentation](https://authzed.com/docs/spicedb/concepts/consistency) illustrates why freshness is a separate systems contract; no SpiceDB connector is included here.
- SQLite admission/release snapshots cannot atomically control remote providers, output networks, or calls that bypass this SDK. Already delivered data cannot be recalled. Output/action permission and exactly-once execution are separate concerns.
- HMAC tickets protect against client alteration when the store/key remain trusted. They do not prove provenance against a malicious operator, prevent rollback of a compromised database, encrypt source storage, or attest that a model actually consumed the capsule.
- New database files are created with 0600 permissions. Existing file permissions, directory permissions, encrypted storage, backups, secret rotation and key custody remain operator responsibilities. SQLite retains retired source content and lifecycle history. This is not secure deletion or a regulatory compliance implementation.
- Timing, status, source IDs, and lifecycle metadata are not an oblivious-query privacy protocol. Use opaque identifiers. Optimizer graph diagnostics are not returned by the example reader HTTP API.
- BDDs can grow exponentially; bounded compilation is mandatory. Query complexity can still consume work up to the configured budget. The example HTTP adapter is loopback-only and has body/time limits, but is not a production admission-control or high-availability service.

Please report vulnerabilities privately using GitHub private reporting when available. Otherwise open a minimal issue requesting a private reporting route, without private customer data or exploit details. Never attach a real context packet, token file, database, or ticket key to a public issue.
