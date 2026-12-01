import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from basisgate import (
    CompileLimit,
    Conflict,
    InvalidPolicy,
    NotAuthorized,
    StaleTicket,
    Store,
    all_of,
    any_of,
)


def release(store, context, principal="alice", audience="chat-1"):
    return store.release(
        principal,
        context.ticket,
        audience=audience,
        context_sha256=context.context_sha256,
    )


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "state.db"
        self.store = Store(self.path, tenant="acme")
        self.a = self.store.put_source(
            "a", "Private contract: price is 90.", readers=["alice"], cost=2
        )
        self.b = self.store.put_source(
            "b", "Public catalogue: price is 90.", readers=["*"], cost=3
        )
        self.store.put_claim("price", "Price is 90.", any_of(self.a, self.b))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def prepare(self, principal="alice", ids=None, **kwargs):
        return self.store.prepare(
            principal, ids or ["price"], audience="chat-1", **kwargs
        )

    def test_exact_selected_basis_cannot_silently_rebind_after_revocation(self):
        context = self.prepare()
        self.assertEqual([e["source"] for e in context.evidence], ["a"])
        self.store.set_reader(self.a, "alice", False)
        with self.assertRaises(StaleTicket):
            release(self.store, context)
        fresh = self.prepare()
        self.assertEqual([e["source"] for e in fresh.evidence], ["b"])
        self.assertTrue(release(self.store, fresh)["authorized"])

    def test_and_dependencies_require_every_source(self):
        self.store.put_claim("combined", "A conjunction.", all_of(self.a, self.b))
        with self.assertRaises(NotAuthorized):
            self.prepare("bob", ["combined"])
        self.assertTrue(self.prepare("alice", ["combined"]).ticket)

    def test_tenant_principal_audience_and_context_cannot_be_swapped(self):
        context = self.prepare()
        for actor, audience, digest in [
            ("bob", "chat-1", context.context_sha256),
            ("alice", "other-chat", context.context_sha256),
            ("alice", "chat-1", "0" * 64),
        ]:
            with self.assertRaises(StaleTicket):
                self.store.release(
                    actor, context.ticket, audience=audience, context_sha256=digest
                )
        with Store(self.path, tenant="other-company") as other:
            with self.assertRaises(NotAuthorized):
                other.prepare("alice", ["price"], audience="chat-1")
            with self.assertRaises(StaleTicket):
                release(other, context)
        context.evidence[0]["content"] = "Changed after admission"
        with self.assertRaises(StaleTicket):
            release(self.store, context)

    def test_revoke_regrant_and_retire_restore_do_not_resurrect_old_tickets(self):
        context = self.prepare()
        self.store.set_reader(self.a, "alice", False)
        self.store.set_reader(self.a, "alice", True)
        with self.assertRaises(StaleTicket):
            release(self.store, context)
        context = self.prepare()
        self.store.retire_source(self.a)
        self.store.put_source(
            "a", "Private contract: price is 90.", readers=["alice"], cost=2
        )
        with self.assertRaises(StaleTicket):
            release(self.store, context)
        self.assertTrue(release(self.store, self.prepare())["authorized"])

    def test_new_public_grant_does_not_invalidate_a_live_private_grant(self):
        context = self.prepare()
        self.store.set_reader(self.a, "*", True)
        self.assertTrue(release(self.store, context)["authorized"])
        self.store.set_reader(self.a, "alice", False)
        with self.assertRaises(StaleTicket):
            release(self.store, context)
        self.assertTrue(self.prepare("bob").ticket)

    def test_source_update_invalidates_old_derivations_without_mutating_claim_text(
        self,
    ):
        context = self.prepare()
        self.store.put_source(
            "a", "Private contract: price is now 95.", readers=["alice"], cost=2
        )
        with self.assertRaises(StaleTicket):
            release(self.store, context)
        self.assertEqual([e["source"] for e in self.prepare().evidence], ["b"])

    def test_conservative_summary_closure_includes_parent_claim_lifecycle(self):
        parent = self.prepare()
        self.store.record_derivation(
            "alice",
            parent.ticket,
            "summary",
            "A summary based on the admitted context.",
            audience="chat-1",
            context_sha256=parent.context_sha256,
        )
        child = self.prepare(ids=["summary"])
        self.assertTrue(release(self.store, child)["authorized"])
        self.store.remove_claim("price")
        with self.assertRaises(NotAuthorized):
            self.prepare(ids=["summary"])
        with self.assertRaises(StaleTicket):
            release(self.store, child)
        self.store.put_claim("price", "Price is 90.", any_of(self.a, self.b))
        with self.assertRaises(NotAuthorized):
            self.prepare(ids=["summary"])
        with self.assertRaises(StaleTicket):
            release(self.store, parent)

    def test_opaque_summary_cannot_drop_a_sensitive_input(self):
        self.store.put_claim("combined", "Combined evidence.", all_of(self.a, self.b))
        context = self.prepare(ids=["combined"])
        self.store.record_derivation(
            "alice",
            context.ticket,
            "summary",
            "Opaque generated summary.",
            audience="chat-1",
            context_sha256=context.context_sha256,
        )
        with self.assertRaises(NotAuthorized):
            self.prepare("bob", ["summary"])
        self.store.retire_source(self.a)
        with self.assertRaises(NotAuthorized):
            self.prepare(ids=["summary"])

    def test_claim_replacement_and_remove_recreate_block_old_tickets(self):
        context = self.prepare()
        with self.assertRaises(Conflict):
            self.store.put_claim("price", "Different price.", any_of(self.a, self.b))
        self.store.remove_claim("price")
        self.store.put_claim("price", "Price is 90.", any_of(self.a, self.b))
        with self.assertRaises(StaleTicket):
            release(self.store, context)
        context = self.prepare()
        self.store.put_claim("price", "Price is now 95.", all_of(self.a), replace=True)
        with self.assertRaises(StaleTicket):
            release(self.store, context)

    def test_expiry_ticket_tampering_and_malformed_tickets(self):
        clock = [1000.0]
        with Store(":memory:", clock=lambda: clock[0]) as store:
            ref = store.put_source("x", "A source.", readers=["alice"])
            store.put_claim("claim", "A claim.", all_of(ref))
            context = store.prepare("alice", ["claim"], audience="chat-1", ttl=10)
            clock[0] = 1010.0
            with self.assertRaises(StaleTicket):
                release(store, context)
            clock[0] = 999.0
            with self.assertRaises(StaleTicket):
                release(store, context)
        context = self.prepare()
        for ticket in ["", "a.b.c", "!.x", context.ticket[:-6] + "aaaaaa"]:
            with self.assertRaises(StaleTicket):
                self.store.release(
                    "alice",
                    ticket,
                    audience="chat-1",
                    context_sha256=context.context_sha256,
                )

    def test_byte_limits_validation_and_internal_guards(self):
        with self.assertRaises(CompileLimit):
            self.prepare(max_context_bytes=1)
        for bad in [True, -1, 1.2]:
            with self.assertRaises(InvalidPolicy):
                self.store.put_source("bad", "value", readers=["alice"], cost=bad)
        with self.assertRaises(InvalidPolicy):
            self.store.put_source("bad", "\ud800", readers=["alice"])
        with self.assertRaises(InvalidPolicy):
            self.store.put_source("bg-claim/forged", "x", readers=["*"])
        context = self.prepare()
        self.assertFalse(
            any(e["source"].startswith("bg-claim/") for e in context.evidence)
        )
        self.assertEqual(
            context.evidence_bytes,
            sum(len(e["content"].encode()) for e in context.evidence),
        )
        self.assertEqual(
            context.context_sha256,
            hashlib.sha256(context.render().encode()).hexdigest(),
        )

    def test_restart_and_new_process_preserve_revocation(self):
        context = self.prepare()
        self.store.set_reader(self.a, "alice", False)
        script = """import json,sys\nfrom basisgate import Store,NotAuthorized\np=json.loads(sys.argv[2])\nwith Store(sys.argv[1],tenant="acme") as s:\n try:s.release("alice",p["ticket"],audience="chat-1",context_sha256=p["digest"])\n except NotAuthorized: print("BLOCKED");sys.exit(0)\n sys.exit(7)"""
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                script,
                str(self.path),
                json.dumps(
                    {"ticket": context.ticket, "digest": context.context_sha256}
                ),
            ],
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "BLOCKED")
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_other_process_connection_cannot_release_after_committed_cut(self):
        context = self.prepare()
        ready = threading.Event()
        cut = threading.Event()
        outcomes = []

        def worker():
            with Store(self.path, tenant="acme") as second:
                ready.set()
                cut.wait(5)
                try:
                    release(second, context)
                    outcomes.append("allowed")
                except StaleTicket:
                    outcomes.append("blocked")

        thread = threading.Thread(target=worker)
        thread.start()
        self.assertTrue(ready.wait(5))
        self.store.set_reader(self.a, "alice", False)
        cut.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(outcomes, ["blocked"])


if __name__ == "__main__":
    unittest.main()


class BatchTests(unittest.TestCase):
    def test_failed_import_rolls_back_sources_claims_and_epoch(self):
        with Store(":memory:") as store:
            with self.assertRaises(InvalidPolicy), store.batch():
                source = store.put_source("x", "source", readers=["alice"])
                store.put_claim("one", "A claim.", all_of(source))
                store.put_claim("two", "Invalid.", {"all": []})
            with self.assertRaises(NotAuthorized):
                store.prepare("alice", ["one"], audience="a")
            self.assertEqual(
                store.db.execute("SELECT epoch FROM tenants").fetchone()[0], 0
            )

    def test_unselected_alternative_revocation_does_not_cancel_context(self):
        with Store(":memory:") as store:
            a = store.put_source("a", "first", readers=["alice"], cost=1)
            b = store.put_source("b", "second", readers=["alice"], cost=2)
            store.put_claim("claim", "A claim.", any_of(a, b))
            context = store.prepare("alice", ["claim"], audience="chat-1")
            store.set_reader(b, "alice", False)
            self.assertTrue(release(store, context)["authorized"])


class DatabaseIdentityTests(unittest.TestCase):
    def test_unrelated_database_is_rejected_without_changing_its_contents(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "other.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE customer_records(value TEXT)")
            db.execute("INSERT INTO customer_records VALUES('preserve')")
            db.commit()
            db.close()
            before = path.read_bytes()
            with self.assertRaises(InvalidPolicy):
                Store(path)
            self.assertEqual(path.read_bytes(), before)

    def test_unsupported_future_schema_is_not_implicitly_opened(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "future.db"
            with Store(path):
                pass
            db = sqlite3.connect(path)
            db.execute("PRAGMA user_version=99")
            db.close()
            with self.assertRaises(InvalidPolicy):
                Store(path)
