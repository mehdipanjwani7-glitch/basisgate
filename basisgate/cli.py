from __future__ import annotations

import argparse
import json
import secrets
import sqlite3
import sys
from pathlib import Path

from . import BasisGateError, CompileLimit, NotAuthorized, Ref, Store, __version__
from .ingest import ingest


def load(path, limit=16_000_000):
    file = Path(path)
    if file.stat().st_size > limit:
        raise ValueError("Input file exceeds size limit.")
    return json.loads(file.read_text())


def emit(value):
    print(json.dumps(value, indent=2, ensure_ascii=True, allow_nan=False))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="BasisGate — compile shared evidence into currently authorized AI context."
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "--db",
        default="basisgate.db",
        help="Local SQLite database (default: basisgate.db).",
    )
    parser.add_argument(
        "--tenant", default="default", help="Trusted application tenant scope."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser(
        "ingest", help="Atomically import a trusted, explicit evidence dataset."
    )
    p.add_argument("dataset")
    p.add_argument("--replace", action="store_true")
    p = commands.add_parser(
        "prepare", help="Build authorized context and an exact-basis release ticket."
    )
    p.add_argument("claims", nargs="+")
    p.add_argument("--principal", required=True)
    p.add_argument("--audience", required=True)
    p = commands.add_parser(
        "release",
        help="Recheck a saved context packet before a protected consumer releases output.",
    )
    p.add_argument("packet")
    p.add_argument("--principal", required=True)
    p.add_argument("--audience", required=True)
    p = commands.add_parser("grant")
    p.add_argument("source")
    p.add_argument("version")
    p.add_argument("--principal", required=True)
    p.add_argument("--allow", action=argparse.BooleanOptionalAction, required=True)
    p = commands.add_parser("retire")
    p.add_argument("source")
    p.add_argument("version")
    p = commands.add_parser("serve", help="Run the loopback-only integration example.")
    p.add_argument("--tokens", required=True)
    p.add_argument("--port", type=int, default=4190)
    p = commands.add_parser(
        "make-tokens",
        help="Create a new private local token file. Does not print secrets.",
    )
    p.add_argument("output")
    p.add_argument("--principal", default="alice")
    args = parser.parse_args(argv)
    try:
        if args.command == "make-tokens":
            import os

            payload = {
                "readers": {secrets.token_urlsafe(32): args.principal},
                "admin_token": secrets.token_urlsafe(32),
            }
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as file:
                json.dump(payload, file)
            emit(
                {
                    "created": args.output,
                    "permissions": "0600",
                    "secrets_printed": False,
                }
            )
            return 0
        with Store(args.db, tenant=args.tenant) as store:
            if args.command == "ingest":
                emit(ingest(store, load(args.dataset), replace=args.replace))
            elif args.command == "prepare":
                emit(
                    store.prepare(
                        args.principal, args.claims, audience=args.audience
                    ).data()
                )
            elif args.command == "release":
                packet = load(args.packet, 2_000_000)
                # Recompute the digest from the actual packet, not its untrusted stored label.
                import hashlib

                from .expr import canonical

                actual = hashlib.sha256(
                    canonical(
                        {
                            "role": "untrusted_evidence",
                            "claims": packet["claims"],
                            "evidence": packet["evidence"],
                        }
                    ).encode()
                ).hexdigest()
                emit(
                    store.release(
                        args.principal,
                        packet["ticket"],
                        audience=args.audience,
                        context_sha256=actual,
                    )
                )
            elif args.command == "grant":
                emit(
                    {
                        "epoch": store.set_reader(
                            Ref(args.source, args.version), args.principal, args.allow
                        )
                    }
                )
            elif args.command == "retire":
                emit({"epoch": store.retire_source(Ref(args.source, args.version))})
            elif args.command == "serve":
                from .server import API

                tokens = load(args.tokens, 1_000_000)
                server = API(store, tokens["readers"], tokens["admin_token"]).server(
                    args.port
                )
                print(
                    f"BasisGate integration example: http://127.0.0.1:{server.server_port}",
                    flush=True,
                )
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
                finally:
                    server.server_close()
        return 0
    except NotAuthorized as error:
        print(json.dumps({"status": "denied", "error": str(error)}), file=sys.stderr)
        return 3
    except CompileLimit as error:
        print(
            json.dumps({"status": "indeterminate", "error": str(error)}),
            file=sys.stderr,
        )
        return 2
    except (
        BasisGateError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        sqlite3.Error,
    ) as error:
        print(json.dumps({"status": "error", "error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
