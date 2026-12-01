import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

from basisgate import Store
from basisgate.ingest import ingest
from basisgate.server import API

ALICE = "test-alice-token-" + "a" * 32
BOB = "test-bob-token-" + "b" * 32
ADMIN = "test-admin-token-" + "c" * 32
DATASET = Path(__file__).resolve().parents[1] / "examples/company.json"


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:", tenant="acme")
        self.imported = ingest(self.store, json.loads(DATASET.read_text()))
        self.server = API(self.store, {ALICE: "alice", BOB: "bob"}, ADMIN).server()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.store.close()

    def request(self, path, body=None, token=ALICE, host=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        data = json.dumps(body or {}).encode()
        headers = {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
        }
        if host:
            headers["Host"] = host
        conn.request("POST", path, data, headers)
        response = conn.getresponse()
        result = response.status, json.loads(response.read())
        conn.close()
        return result

    def test_real_http_prepare_revoke_release_and_fresh_alternative(self):
        status, packet = self.request(
            "/v1/context", {"claim_ids": ["delivery", "returns"], "audience": "chat-1"}
        )
        self.assertEqual(status, 200, packet)
        self.assertEqual(packet["cost"], 3)
        self.assertNotIn("stats", packet)
        hand = self.imported["sources"]["published-handbook"]
        status, _ = self.request(
            "/v1/grant", {**hand, "principal": "*", "allowed": False}, ADMIN
        )
        self.assertEqual(status, 200)
        status, _ = self.request(
            "/v1/release",
            {k: packet[k] for k in ["ticket", "context_sha256"]}
            | {"audience": "chat-1"},
        )
        self.assertEqual(status, 403)
        status, fresh = self.request(
            "/v1/context", {"claim_ids": ["delivery", "returns"], "audience": "chat-1"}
        )
        self.assertEqual(status, 200, fresh)
        self.assertEqual(fresh["cost"], 4)
        status, _ = self.request(
            "/v1/context",
            {"claim_ids": ["delivery", "returns"], "audience": "chat-1"},
            BOB,
        )
        self.assertEqual(status, 403)

    def test_client_cannot_choose_identity_or_mutate_grants(self):
        status, _ = self.request(
            "/v1/context",
            {"claim_ids": ["discount-applicable"], "audience": "chat-1"},
            BOB,
        )
        self.assertEqual(status, 403)
        status, _ = self.request(
            "/v1/context",
            {
                "claim_ids": ["discount-applicable"],
                "audience": "chat-1",
                "principal": "alice",
            },
            BOB,
        )
        self.assertEqual(status, 400)
        source = self.imported["sources"]["signed-contract"]
        status, _ = self.request(
            "/v1/grant", {**source, "principal": "bob", "allowed": True}, BOB
        )
        self.assertEqual(status, 403)
        status, _ = self.request(
            "/v1/context", {"claim_ids": ["delivery"], "audience": "a"}, "not-a-token"
        )
        self.assertEqual(status, 401)

    def test_ticket_cannot_cross_authenticated_readers(self):
        status, packet = self.request(
            "/v1/context", {"claim_ids": ["delivery"], "audience": "chat-1"}
        )
        self.assertEqual(status, 200)
        status, _ = self.request(
            "/v1/release",
            {
                "ticket": packet["ticket"],
                "context_sha256": packet["context_sha256"],
                "audience": "chat-1",
            },
            BOB,
        )
        self.assertEqual(status, 403)

    def test_rebinding_hosts_and_untyped_gate_values_are_rejected(self):
        status, _ = self.request(
            "/v1/context",
            {"claim_ids": ["delivery"], "audience": "a"},
            host="attacker.example",
        )
        self.assertEqual(status, 400)
        source = self.imported["sources"]["signed-contract"]
        status, _ = self.request(
            "/v1/grant", {**source, "principal": "bob", "allowed": "false"}, ADMIN
        )
        self.assertEqual(status, 400)


class CLITests(unittest.TestCase):
    def test_package_cli_roundtrip_and_actual_packet_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "state.db"
            packet = Path(directory) / "packet.json"
            command = [sys.executable, "-m", "basisgate", "--db", str(db)]

            def run(*args):
                return subprocess.run(
                    command + list(args), capture_output=True, check=False, text=True
                )

            imported = run("ingest", str(DATASET))
            self.assertEqual(imported.returncode, 0, imported.stderr)
            prepared = run(
                "prepare",
                "delivery",
                "returns",
                "--principal",
                "alice",
                "--audience",
                "chat-1",
            )
            self.assertEqual(prepared.returncode, 0, prepared.stderr)
            packet.write_text(prepared.stdout)
            valid = run(
                "release", str(packet), "--principal", "alice", "--audience", "chat-1"
            )
            self.assertEqual(valid.returncode, 0, valid.stderr)
            data = json.loads(packet.read_text())
            data["evidence"][0]["content"] = "Changed bytes"
            packet.write_text(json.dumps(data))
            self.assertEqual(
                run(
                    "release",
                    str(packet),
                    "--principal",
                    "alice",
                    "--audience",
                    "chat-1",
                ).returncode,
                3,
            )
            self.assertEqual(
                run(
                    "prepare",
                    "discount-applicable",
                    "--principal",
                    "bob",
                    "--audience",
                    "chat-1",
                ).returncode,
                3,
            )

    def test_generated_tokens_are_private_and_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tokens.json"
            command = [sys.executable, "-m", "basisgate", "make-tokens", str(path)]
            first = subprocess.run(command, capture_output=True, check=False, text=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            data = json.loads(path.read_text())
            self.assertNotIn(data["admin_token"], first.stdout)
            second = subprocess.run(
                command, capture_output=True, check=False, text=True
            )
            self.assertEqual(second.returncode, 2)
            self.assertEqual(json.loads(path.read_text()), data)
            if sys.platform != "win32":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)


class OfflineTests(unittest.TestCase):
    def test_compiler_and_store_run_with_network_calls_blocked(self):
        script = """import sys\ndef block(event,args):\n if event in {"socket.connect","socket.getaddrinfo"}:raise RuntimeError("network denied")\nsys.addaudithook(block)\nfrom basisgate import Store,all_of\nwith Store(":memory:") as s:\n r=s.put_source("x","evidence",readers=["alice"])\n s.put_claim("c","claim",all_of(r))\n c=s.prepare("alice",["c"],audience="offline")\n assert s.release("alice",c.ticket,audience="offline",context_sha256=c.context_sha256)["authorized"]\n print("OFFLINE_OK")"""
        result = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, check=False, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "OFFLINE_OK")
