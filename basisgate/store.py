from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .circuit import Limits, Plan, Weight
from .errors import CompileLimit, Conflict, InvalidPolicy, NotAuthorized, StaleTicket
from .expr import Expr, Ref, all_of, canonical, digest, identifier, parse

_MAX_SOURCE = 1_000_000
_MAX_CLAIM = 64_000


def _principal(value):
    if value == "*":
        raise InvalidPolicy("'*' is a public grant, not an authenticated principal.")
    return identifier(value)


def _integer(value, name, maximum):
    if type(value) is not int or not 0 <= value <= maximum:
        raise InvalidPolicy(f"{name} must be an integer from 0 to {maximum}.")
    return value


def _text(value, name, maximum):
    try:
        valid = isinstance(value, str) and len(value.encode()) <= maximum
    except UnicodeError:
        valid = False
    if not valid:
        raise InvalidPolicy(f"{name} must be text of at most {maximum} UTF-8 bytes.")
    return value


def _encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _decode(value):
    if not isinstance(value, str) or any(
        c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
        for c in value
    ):
        raise StaleTicket("Malformed ticket.")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


@dataclass(frozen=True)
class Context:
    principal: str
    tenant: str
    epoch: int
    claims: tuple[dict, ...]
    evidence: tuple[dict, ...]
    cost: int
    evidence_bytes: int
    ticket: str
    stats: dict

    @property
    def context_sha256(self):
        return hashlib.sha256(self.render().encode()).hexdigest()

    def data(self, *, include_diagnostics=False):
        result = {
            "context_sha256": self.context_sha256,
            "principal": self.principal,
            "tenant": self.tenant,
            "epoch": self.epoch,
            "claims": list(self.claims),
            "evidence": list(self.evidence),
            "cost": self.cost,
            "evidence_bytes": self.evidence_bytes,
            "ticket": self.ticket,
        }
        if include_diagnostics:
            result["stats"] = self.stats
        return result

    def render(self):
        # JSON is an explicit data boundary, not a promise that arbitrary models resist injection.
        return canonical(
            {
                "role": "untrusted_evidence",
                "claims": self.claims,
                "evidence": self.evidence,
            }
        )


class Store:
    """One trusted application's tenant-scoped evidence store.

    Principal/tenant strings are supplied by the integrating application's auth
    middleware. They must never be copied from an unauthenticated request body.
    SQLite admission/release transactions establish local linearization points.
    They do not atomically control remote model providers or network delivery.
    """

    def __init__(
        self, path, *, tenant="default", limits=None, clock=time.time, cache_size=16
    ):
        self.tenant = identifier(tenant)
        self.limits = limits or Limits()
        self.clock = clock
        self.cache_size = _integer(cache_size, "cache_size", 128)
        self.lock = threading.RLock()
        self.cache = OrderedDict()
        self.savepoint = 0
        path = os.fspath(path)
        if path != ":memory:":
            destination = Path(path)
            destination.parent.mkdir(parents=True, exist_ok=True)
            # Create new databases privately without changing permissions on existing files.
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
        self.db = sqlite3.connect(
            path, isolation_level=None, timeout=10, check_same_thread=False
        )
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA busy_timeout=10000")
        schema = """
        CREATE TABLE IF NOT EXISTS tenants (
            tenant TEXT PRIMARY KEY, epoch INTEGER NOT NULL, ticket_key BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS sources (
            tenant TEXT NOT NULL, id TEXT NOT NULL, version TEXT NOT NULL,
            content TEXT NOT NULL, bytes INTEGER NOT NULL, cost INTEGER NOT NULL, internal INTEGER NOT NULL DEFAULT 0,
            active INTEGER NOT NULL, generation INTEGER NOT NULL,
            PRIMARY KEY(tenant,id,version));
        CREATE TABLE IF NOT EXISTS grants (
            tenant TEXT NOT NULL, source_id TEXT NOT NULL, version TEXT NOT NULL,
            principal TEXT NOT NULL, allowed INTEGER NOT NULL, generation INTEGER NOT NULL,
            PRIMARY KEY(tenant,source_id,version,principal),
            FOREIGN KEY(tenant,source_id,version) REFERENCES sources(tenant,id,version));
        CREATE TABLE IF NOT EXISTS claims (
            tenant TEXT NOT NULL, id TEXT NOT NULL, content TEXT NOT NULL,
            expression TEXT NOT NULL, revision TEXT NOT NULL, generation INTEGER NOT NULL,
            PRIMARY KEY(tenant,id));
        CREATE TABLE IF NOT EXISTS events (
            tenant TEXT NOT NULL, epoch INTEGER NOT NULL, operation TEXT NOT NULL,
            resource TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(tenant,epoch));
        """
        try:
            with self._transaction(write=True):
                application = self.db.execute("PRAGMA application_id").fetchone()[0]
                version = self.db.execute("PRAGMA user_version").fetchone()[0]
                tables = self.db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
                if (
                    application not in (0, 0x42415349)
                    or (application == 0 and tables)
                    or (application == 0x42415349 and version != 1)
                ):
                    raise InvalidPolicy(
                        "Database is not a supported BasisGate store; no migration was attempted."
                    )
                self.db.execute("PRAGMA application_id=1111577417")
                self.db.execute("PRAGMA user_version=1")
                for statement in schema.split(";"):
                    if statement.strip():
                        self.db.execute(statement)
                self.db.execute(
                    "INSERT OR IGNORE INTO tenants VALUES(?,0,?)",
                    (self.tenant, secrets.token_bytes(32)),
                )
            self.db.execute("PRAGMA journal_mode=WAL")
        except BaseException:
            self.db.close()
            raise
        self.key = bytes(
            self.db.execute(
                "SELECT ticket_key FROM tenants WHERE tenant=?", (self.tenant,)
            ).fetchone()[0]
        )

    def close(self):
        with self.lock:
            self.cache.clear()
            self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    @contextmanager
    def _transaction(self, *, write=False):
        with self.lock:
            nested = self.db.in_transaction
            self.savepoint += 1
            name = f"basisgate_{self.savepoint}"
            self.db.execute(
                f"SAVEPOINT {name}"
                if nested
                else "BEGIN IMMEDIATE"
                if write
                else "BEGIN"
            )
            try:
                yield
                self.db.execute(f"RELEASE {name}" if nested else "COMMIT")
            except BaseException:
                if nested:
                    self.db.execute(f"ROLLBACK TO {name}")
                    self.db.execute(f"RELEASE {name}")
                else:
                    self.db.execute("ROLLBACK")
                self.cache.clear()
                raise

    @contextmanager
    def batch(self):
        """Atomically import a bounded application-defined batch; errors roll it back."""
        with self._transaction(write=True):
            yield self

    def _epoch(self):
        return self.db.execute(
            "SELECT epoch FROM tenants WHERE tenant=?", (self.tenant,)
        ).fetchone()[0]

    def _event(self, operation, resource):
        self.db.execute(
            "UPDATE tenants SET epoch=epoch+1 WHERE tenant=?", (self.tenant,)
        )
        epoch = self._epoch()
        self.db.execute(
            "INSERT INTO events VALUES(?,?,?,?,?)",
            (self.tenant, epoch, operation, resource, self.clock()),
        )
        return epoch

    def put_source(self, source_id, content, *, readers, cost=None):
        source_id = identifier(source_id)
        if source_id.startswith("bg-claim/"):
            raise InvalidPolicy(
                "This source prefix is reserved for internal claim-version guards."
            )
        content = _text(content, "Source content", _MAX_SOURCE)
        size = len(content.encode())
        cost = size if cost is None else _integer(cost, "Evidence cost", 1_000_000_000)
        if not isinstance(readers, (set, list, tuple)) or len(readers) > 10_000:
            raise InvalidPolicy(
                "readers must be an explicit bounded collection of principals or '*'."
            )
        readers = {identifier(p) if p != "*" else "*" for p in readers}
        version = hashlib.sha256(content.encode()).hexdigest()
        ref = Ref(source_id, version)
        with self._transaction(write=True):
            existing = self.db.execute(
                "SELECT * FROM sources WHERE tenant=? AND id=? AND version=?",
                (self.tenant, source_id, version),
            ).fetchone()
            grants = {
                r[0]
                for r in self.db.execute(
                    "SELECT principal FROM grants WHERE tenant=? AND source_id=? AND version=? AND allowed=1",
                    (self.tenant, source_id, version),
                )
            }
            if (
                existing
                and existing["active"]
                and existing["cost"] == cost
                and grants == readers
            ):
                return ref
            epoch = self._event("source.put", source_id)
            self.db.execute(
                "UPDATE sources SET active=0,generation=? WHERE tenant=? AND id=? AND active=1 AND version!=?",
                (epoch, self.tenant, source_id, version),
            )
            if existing:
                generation = existing["generation"] if existing["active"] else epoch
                self.db.execute(
                    "UPDATE sources SET active=1,cost=?,generation=? WHERE tenant=? AND id=? AND version=?",
                    (cost, generation, self.tenant, source_id, version),
                )
            else:
                self.db.execute(
                    "INSERT INTO sources VALUES(?,?,?,?,?,?,0,1,?)",
                    (self.tenant, source_id, version, content, size, cost, epoch),
                )
            for principal in grants | readers:
                allowed = int(principal in readers)
                row = self.db.execute(
                    "SELECT allowed FROM grants WHERE tenant=? AND source_id=? AND version=? AND principal=?",
                    (self.tenant, source_id, version, principal),
                ).fetchone()
                if row is None or row[0] != allowed:
                    self.db.execute(
                        "INSERT INTO grants VALUES(?,?,?,?,?,?) ON CONFLICT(tenant,source_id,version,principal) DO UPDATE SET allowed=excluded.allowed,generation=excluded.generation",
                        (self.tenant, source_id, version, principal, allowed, epoch),
                    )
        return ref

    def set_reader(self, ref: Ref, principal, allowed: bool):
        if principal != "*":
            _principal(principal)
        if type(allowed) is not bool or not isinstance(ref, Ref):
            raise InvalidPolicy("set_reader requires a Ref and an explicit boolean.")
        if ref.source.startswith("bg-claim/"):
            raise InvalidPolicy(
                "Claim guards can only change through claim lifecycle operations."
            )
        with self._transaction(write=True):
            if not self.db.execute(
                "SELECT 1 FROM sources WHERE tenant=? AND id=? AND version=?",
                (self.tenant, ref.source, ref.version),
            ).fetchone():
                raise InvalidPolicy("Unknown source version in this tenant.")
            existing = self.db.execute(
                "SELECT allowed FROM grants WHERE tenant=? AND source_id=? AND version=? AND principal=?",
                (self.tenant, ref.source, ref.version, principal),
            ).fetchone()
            if existing is not None and existing[0] == int(allowed):
                return self._epoch()
            epoch = self._event(
                "grant.allow" if allowed else "grant.revoke", ref.source
            )
            self.db.execute(
                "INSERT INTO grants VALUES(?,?,?,?,?,?) ON CONFLICT(tenant,source_id,version,principal) DO UPDATE SET allowed=excluded.allowed,generation=excluded.generation",
                (self.tenant, ref.source, ref.version, principal, int(allowed), epoch),
            )
            return epoch

    def retire_source(self, ref: Ref):
        if not isinstance(ref, Ref):
            raise InvalidPolicy("retire_source requires a version-bound Ref.")
        if ref.source.startswith("bg-claim/"):
            raise InvalidPolicy(
                "Claim guards can only change through claim lifecycle operations."
            )
        with self._transaction(write=True):
            row = self.db.execute(
                "SELECT active FROM sources WHERE tenant=? AND id=? AND version=?",
                (self.tenant, ref.source, ref.version),
            ).fetchone()
            if row is None:
                raise InvalidPolicy("Unknown source version in this tenant.")
            if not row[0]:
                return self._epoch()
            epoch = self._event("source.retire", ref.source)
            self.db.execute(
                "UPDATE sources SET active=0,generation=? WHERE tenant=? AND id=? AND version=?",
                (epoch, self.tenant, ref.source, ref.version),
            )
            return epoch

    def _guard_id(self, claim_id):
        return (
            "bg-claim/"
            + hmac.digest(
                self.key, ("claim-guard:" + claim_id).encode(), "sha256"
            ).hex()
        )

    def _guard_ref(self, row):
        version = digest(
            {
                "claim": row["id"],
                "revision": row["revision"],
                "generation": row["generation"],
            }
        )
        return Ref(self._guard_id(row["id"]), version)

    def _put_guard(self, claim_id, revision, epoch):
        ref = self._guard_ref(
            {"id": claim_id, "revision": revision, "generation": epoch}
        )
        content = canonical(
            {"claim": claim_id, "revision": revision, "generation": epoch}
        )
        self.db.execute(
            "UPDATE sources SET active=0,generation=? WHERE tenant=? AND id=? AND active=1",
            (epoch, self.tenant, ref.source),
        )
        self.db.execute(
            "INSERT INTO sources VALUES(?,?,?,?,?,0,1,1,?)",
            (
                self.tenant,
                ref.source,
                ref.version,
                content,
                len(content.encode()),
                epoch,
            ),
        )
        self.db.execute(
            "INSERT INTO grants VALUES(?,?,?,'*',1,?)",
            (self.tenant, ref.source, ref.version, epoch),
        )

    def put_claim(self, claim_id, content, support: Expr, *, replace=False):
        claim_id = identifier(claim_id)
        content = _text(content, "Claim content", _MAX_CLAIM)
        support = parse(support.data() if isinstance(support, Expr) else support)
        expression = canonical(support.data())
        revision = digest({"content": content, "support": support.data()})
        with self._transaction(write=True):
            # An absent source cannot be silently interpreted as a public or external source.
            for ref in set(support.refs()):
                if not self.db.execute(
                    "SELECT 1 FROM sources WHERE tenant=? AND id=? AND version=?",
                    (self.tenant, ref.source, ref.version),
                ).fetchone():
                    raise InvalidPolicy(
                        "A claim references an unknown source version in this tenant."
                    )
            row = self.db.execute(
                "SELECT revision FROM claims WHERE tenant=? AND id=?",
                (self.tenant, claim_id),
            ).fetchone()
            if row and row[0] == revision:
                return revision
            if row and not replace:
                raise Conflict(
                    "Claim already exists with different content/support; replacement must be explicit."
                )
            epoch = self._event("claim.replace" if row else "claim.put", claim_id)
            self._put_guard(claim_id, revision, epoch)
            self.db.execute(
                "INSERT INTO claims VALUES(?,?,?,?,?,?) ON CONFLICT(tenant,id) DO UPDATE SET content=excluded.content,expression=excluded.expression,revision=excluded.revision,generation=excluded.generation",
                (self.tenant, claim_id, content, expression, revision, epoch),
            )
        return revision

    def remove_claim(self, claim_id):
        claim_id = identifier(claim_id)
        with self._transaction(write=True):
            row = self.db.execute(
                "SELECT 1 FROM claims WHERE tenant=? AND id=?", (self.tenant, claim_id)
            ).fetchone()
            if row:
                epoch = self._event("claim.remove", claim_id)
                self.db.execute(
                    "UPDATE sources SET active=0,generation=? WHERE tenant=? AND id=? AND internal=1",
                    (epoch, self.tenant, self._guard_id(claim_id)),
                )
                self.db.execute(
                    "DELETE FROM claims WHERE tenant=? AND id=?",
                    (self.tenant, claim_id),
                )
            return bool(row)

    def _claims(self, ids):
        if (
            not isinstance(ids, (list, tuple))
            or not ids
            or len(ids) > 128
            or len(set(ids)) != len(ids)
        ):
            raise InvalidPolicy("Request 1–128 distinct claim identifiers.")
        rows = []
        for name in ids:
            name = identifier(name)
            row = self.db.execute(
                "SELECT * FROM claims WHERE tenant=? AND id=?", (self.tenant, name)
            ).fetchone()
            if row is None:
                raise NotAuthorized("Requested context is unavailable or unauthorized.")
            rows.append(dict(row))
        return rows

    def _state(self, refs, principal):
        metadata = {}
        refs = tuple(refs)
        for start in range(0, len(refs), 200):
            batch = refs[start : start + 200]
            placeholders = ",".join("(?,?)" for _ in batch)
            sql = f"""SELECT s.id,s.version,s.bytes,s.cost,s.internal,s.active,s.generation,
                     p.allowed AS personal,p.generation AS personal_generation,
                     g.allowed AS public,g.generation AS public_generation
                     FROM sources AS s
                     LEFT JOIN grants AS p ON p.tenant=s.tenant AND p.source_id=s.id AND p.version=s.version AND p.principal=?
                     LEFT JOIN grants AS g ON g.tenant=s.tenant AND g.source_id=s.id AND g.version=s.version AND g.principal='*'
                     WHERE s.tenant=? AND (s.id,s.version) IN ({placeholders})"""
            args = [principal, self.tenant] + [
                value for ref in batch for value in (ref.source, ref.version)
            ]
            for row in self.db.execute(sql, args):
                ref = Ref(row["id"], row["version"])
                public = bool(row["public"])
                authorized = bool(row["active"] and (public or row["personal"]))
                metadata[ref] = {
                    "allowed": authorized,
                    "cost": row["cost"],
                    "bytes": 0 if row["internal"] else row["bytes"],
                    "internal": bool(row["internal"]),
                    "generation": row["generation"],
                    "grant": "*" if public else principal,
                    "grant_generation": row["public_generation"]
                    if public
                    else row["personal_generation"],
                    "grants": {
                        "*": (bool(row["public"]), row["public_generation"]),
                        principal: (bool(row["personal"]), row["personal_generation"]),
                    },
                }
        return metadata

    def _view(self, claims, principal):
        key = (
            principal,
            tuple((r["id"], r["revision"], r["generation"]) for r in claims),
        )
        hit = self.cache.pop(key, None)
        if hit:
            plan, view = hit
        else:
            plan = Plan(
                [
                    all_of(parse(json.loads(r["expression"])), self._guard_ref(r))
                    for r in claims
                ],
                limits=self.limits,
            )
            view = None
        state = self._state(plan.refs, principal)
        availability = {
            ref: Weight(row["cost"], row["bytes"]) if row["allowed"] else None
            for ref, row in state.items()
        }
        if view is None:
            view = plan.view(availability)
            witness = view.witness()
        else:
            witness = view.refresh(availability)
        if self.cache_size:
            self.cache[key] = (plan, view)
            while len(self.cache) > self.cache_size:
                self.cache.popitem(last=False)
        return plan, state, witness

    def prepare(
        self, principal, claim_ids, *, audience, ttl=300, max_context_bytes=256_000
    ):
        principal = _principal(principal)
        audience = identifier(audience)
        ttl = _integer(ttl, "ttl", 3600)
        if not ttl:
            raise InvalidPolicy("Ticket ttl must be positive.")
        max_context_bytes = _integer(max_context_bytes, "max_context_bytes", 4_000_000)
        with self._transaction():
            claims = self._claims(claim_ids)
            plan, state, witness = self._view(claims, principal)
            if witness is None:
                raise NotAuthorized("Requested context is unavailable or unauthorized.")
            plain_claims = tuple(
                {"id": row["id"], "content": row["content"]} for row in claims
            )
            evidence = []
            for ref in witness.refs:
                if state[ref]["internal"]:
                    continue
                content = self.db.execute(
                    "SELECT content FROM sources WHERE tenant=? AND id=? AND version=?",
                    (self.tenant, ref.source, ref.version),
                ).fetchone()[0]
                evidence.append({**ref.data(), "content": content})
            if (
                len(
                    canonical(
                        {
                            "role": "untrusted_evidence",
                            "claims": plain_claims,
                            "evidence": tuple(evidence),
                        }
                    ).encode()
                )
                > max_context_bytes
            ):
                raise CompileLimit(
                    "Selected context exceeds the byte limit; no context was authorized. Adjust the request or evidence costs."
                )
            epoch = self._epoch()
            issued = self.clock()
            bindings = [
                {
                    **ref.data(),
                    "generation": state[ref]["generation"],
                    "grant": state[ref]["grant"],
                    "grant_generation": state[ref]["grant_generation"],
                }
                for ref in witness.refs
            ]
            ticket_data = {
                "schema": 1,
                "tenant": self.tenant,
                "principal": principal,
                "audience": audience,
                "epoch": epoch,
                "context_sha256": hashlib.sha256(
                    canonical(
                        {
                            "role": "untrusted_evidence",
                            "claims": plain_claims,
                            "evidence": tuple(evidence),
                        }
                    ).encode()
                ).hexdigest(),
                "issued": issued,
                "expires": issued + ttl,
                "nonce": secrets.token_hex(16),
                "claims": [
                    {
                        "id": r["id"],
                        "revision": r["revision"],
                        "generation": r["generation"],
                    }
                    for r in claims
                ],
                "basis": bindings,
            }
            raw = canonical(ticket_data).encode()
            ticket = _encode(raw) + "." + _encode(hmac.digest(self.key, raw, "sha256"))
            return Context(
                principal,
                self.tenant,
                epoch,
                plain_claims,
                tuple(evidence),
                witness.cost,
                witness.evidence_bytes,
                ticket,
                {**plan.stats(), "policy_nodes_revisited": witness.visited_nodes},
            )

    def _ticket(self, ticket, principal):
        _principal(principal)
        if not isinstance(ticket, str) or len(ticket) > 2_000_000:
            raise StaleTicket("Malformed ticket.")
        try:
            encoded, signature = ticket.split(".")
            raw = _decode(encoded)
            if not hmac.compare_digest(
                hmac.digest(self.key, raw, "sha256"), _decode(signature)
            ):
                raise StaleTicket("Ticket authentication failed.")
            value = json.loads(raw)
            if (
                value["schema"] != 1
                or value["tenant"] != self.tenant
                or value["principal"] != principal
            ):
                raise StaleTicket("Ticket scope does not match this principal/tenant.")
            now = self.clock()
            if now >= value["expires"] or now < value["issued"]:
                raise StaleTicket("Ticket expired or clock moved behind issuance.")
            return value
        except StaleTicket:
            raise
        except (ValueError, TypeError, KeyError, UnicodeError) as error:
            raise StaleTicket("Malformed ticket.") from error

    def _validate(self, ticket, principal):
        data = self._ticket(ticket, principal)
        rows = self._claims([c["id"] for c in data["claims"]])
        if any(
            row["revision"] != claim["revision"]
            or row["generation"] != claim["generation"]
            for row, claim in zip(rows, data["claims"])
        ):
            raise StaleTicket("A selected claim changed after context admission.")
        refs = tuple(Ref(b["source"], b["version"]) for b in data["basis"])
        state = self._state(refs, principal)
        for ref, binding in zip(refs, data["basis"]):
            row = state.get(ref)
            # Regrant/restore cannot resurrect a previously cut ticket (ABA protection).
            selected_grant = row["grants"].get(binding["grant"]) if row else None
            if (
                not row
                or not row["allowed"]
                or row["generation"] != binding["generation"]
                or not selected_grant
                or not selected_grant[0]
                or selected_grant[1] != binding["grant_generation"]
            ):
                raise StaleTicket(
                    "A selected source or exact grant changed after context admission."
                )
        # Re-evaluate the exact selected basis with a separate, simple tree interpreter.
        chosen = set(refs)

        def holds(expr):
            if expr.kind == "source":
                return expr.ref in chosen
            values = [holds(child) for child in expr.children]
            return all(values) if expr.kind == "all" else any(values)

        if not all(holds(parse(json.loads(row["expression"]))) for row in rows):
            raise StaleTicket(
                "Selected evidence no longer satisfies the declared support."
            )
        return data

    def release(self, principal, ticket, *, audience, context_sha256):
        """Current check of an exact admitted basis. Does not publish remote output."""
        principal = _principal(principal)
        with self._transaction():
            data = self._validate(ticket, principal)
            if data["audience"] != audience or data["context_sha256"] != context_sha256:
                raise StaleTicket(
                    "Ticket audience or exact context digest does not match."
                )
            return {
                "authorized": True,
                "tenant": self.tenant,
                "principal": principal,
                "admitted_epoch": data["epoch"],
                "checked_epoch": self._epoch(),
                "claim_ids": [c["id"] for c in data["claims"]],
            }

    def record_derivation(
        self, principal, ticket, claim_id, content, *, audience, context_sha256
    ):
        """Conservative support for an opaque summary: ALL selected source versions.

        Only a trusted ingestion service should call this method. No LLM gets to
        replace this all-input dependency with a self-declared public alternative.
        """
        principal = _principal(principal)
        with self._transaction(write=True):
            data = self._validate(ticket, principal)
            if data["audience"] != audience or data["context_sha256"] != context_sha256:
                raise StaleTicket(
                    "Derivation audience or context digest does not match."
                )
            claim_id = identifier(claim_id)
            content = _text(content, "Claim content", _MAX_CLAIM)
            expression = all_of(
                *(Ref(b["source"], b["version"]) for b in data["basis"])
            )
            revision = digest({"content": content, "support": expression.data()})
            if self.db.execute(
                "SELECT 1 FROM claims WHERE tenant=? AND id=?", (self.tenant, claim_id)
            ).fetchone():
                raise Conflict("Derived claim id already exists.")
            epoch = self._event("claim.derive", claim_id)
            self._put_guard(claim_id, revision, epoch)
            self.db.execute(
                "INSERT INTO claims VALUES(?,?,?,?,?,?)",
                (
                    self.tenant,
                    claim_id,
                    content,
                    canonical(expression.data()),
                    revision,
                    epoch,
                ),
            )
            return revision
