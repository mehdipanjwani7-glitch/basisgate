"""Publish recorded engine results, never pretend a browser runs the Python gate."""

import hashlib
import json
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from basisgate import NotAuthorized, Store
from basisgate.ingest import ingest


def build():
    results = json.loads((ROOT / "benchmarks/results.json").read_text())
    codehash = hashlib.sha256(
        b"".join(
            p.name.encode() + b"\0" + p.read_bytes()
            for p in sorted((ROOT / "basisgate").glob("*.py"))
        )
    ).hexdigest()
    if results.get("engine_sha256") != codehash:
        raise RuntimeError(
            "Benchmark fingerprint differs from engine source. Re-run the benchmark before publishing results."
        )
    dataset = json.loads((ROOT / "examples/company.json").read_text())
    frames = []
    with Store(":memory:", tenant="synthetic-company") as store:
        imported = ingest(store, dataset)
        original = store.prepare(
            "alice", ["delivery", "returns"], audience="recorded-lab"
        )

        def capture(title, description):
            try:
                store.release(
                    "alice",
                    original.ticket,
                    audience="recorded-lab",
                    context_sha256=original.context_sha256,
                )
                old = {
                    "allowed": True,
                    "reason": "Exact original evidence and grants remain current.",
                }
            except NotAuthorized as error:
                old = {"allowed": False, "reason": str(error)}
            try:
                fresh = store.prepare(
                    "alice", ["delivery", "returns"], audience="recorded-lab"
                )
                new = {
                    "allowed": True,
                    "sources": [e["source"] for e in fresh.evidence],
                    "cost": fresh.cost,
                    "evidence_bytes": fresh.evidence_bytes,
                }
            except NotAuthorized as error:
                new = {
                    "allowed": False,
                    "sources": [],
                    "cost": None,
                    "reason": str(error),
                }
            from basisgate import Ref

            refs = [Ref(**row) for row in imported["sources"].values()]
            state = store._state(refs, "alice")
            frames.append(
                {
                    "title": title,
                    "description": description,
                    "old_ticket": old,
                    "fresh_context": new,
                    "source_state": {
                        ref.source: row["allowed"] for ref, row in state.items()
                    },
                }
            )

        capture(
            "Admit the shared handbook",
            "Two requested facts share one sufficient published source. The joint cost is 3; independent selection costs 4.",
        )
        from basisgate import Ref

        handbook = Ref(**imported["sources"]["published-handbook"])
        delivery = Ref(**imported["sources"]["delivery-note"])
        store.set_reader(handbook, "*", False)
        capture(
            "Withdraw the handbook grant",
            "The original ticket is blocked. A fresh Alice request can use two independently sufficient private notes, at cost 4.",
        )
        store.set_reader(delivery, "alice", False)
        capture(
            "Withdraw a required private note",
            "No complete basis remains for both requested facts. The gate refuses the whole context; it does not return a partial unprotected answer.",
        )
        store.set_reader(handbook, "*", True)
        capture(
            "Restore access with a new generation",
            "A fresh request can use the handbook again. The pre-revocation ticket stays blocked: regrant does not resurrect an old ticket.",
        )
    assert (
        frames[0]["old_ticket"]["allowed"] and frames[0]["fresh_context"]["cost"] == 3
    )
    assert (
        not frames[1]["old_ticket"]["allowed"]
        and frames[1]["fresh_context"]["cost"] == 4
    )
    assert not frames[2]["fresh_context"]["allowed"]
    assert (
        not frames[3]["old_ticket"]["allowed"]
        and frames[3]["fresh_context"]["cost"] == 3
    )
    count = unittest.defaultTestLoader.discover(str(ROOT / "tests")).countTestCases()
    payload = {
        "schema": 1,
        "version": "0.1.0",
        "engine_sha256": codehash,
        "test_count": count,
        "recorded": True,
        "frames": frames,
        "benchmark": results,
        "methodology": "Recorded executions of the Python Store/compiler against the committed synthetic company fixture. Browser controls replay these records; they do not run the Python enforcement engine.",
    }
    docs = ROOT / "docs"
    docs.mkdir(exist_ok=True)
    for path in (ROOT / "web").iterdir():
        if path.is_file():
            shutil.copyfile(path, docs / path.name)
    (docs / "data.json").write_text(json.dumps(payload, indent=2) + "\n")
    (docs / ".nojekyll").write_text("")
    (docs / "robots.txt").write_text(
        "User-agent: *\nAllow: /\nSitemap: https://mehdipanjwani7-glitch.github.io/basisgate/sitemap.xml\n"
    )
    (docs / "sitemap.xml").write_text(
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://mehdipanjwani7-glitch.github.io/basisgate/</loc></url></urlset>\n'
    )
    print(
        f"Built technical lab from {count} tests and fingerprint-matched benchmark data."
    )


if __name__ == "__main__":
    build()
