"""Loopback integration example. Enterprise deployment supplies its own auth/TLS/ops.

Bearer tokens map to server-owned identities. Request bodies cannot choose a
principal or tenant on reader routes. This server binds only to loopback.
"""

import hmac
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .errors import BasisGateError, CompileLimit, Conflict, InvalidPolicy, NotAuthorized
from .expr import Ref, identifier


class API:
    def __init__(self, store, readers, admin_token):
        if (
            not isinstance(readers, dict)
            or not readers
            or any(
                not isinstance(k, str) or not k.isascii() or len(k) < 24
                for k in readers
            )
        ):
            raise InvalidPolicy(
                "Reader tokens must be explicit strings of at least 24 characters."
            )
        if (
            not isinstance(admin_token, str)
            or not admin_token.isascii()
            or len(admin_token) < 24
            or admin_token in readers
        ):
            raise InvalidPolicy(
                "Admin needs a distinct token of at least 24 characters."
            )
        for identity in readers.values():
            identifier(identity)
            if identity == "*":
                raise InvalidPolicy("A reader token must map to a concrete principal.")
        self.store = store
        self.readers = readers
        self.admin_token = admin_token

    def handler(self):
        api = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "BasisGate/0.1"

            def log_message(self, *args):
                pass  # Tokens, prompts, source text and client bodies must not enter access logs.

            def send(self, status, value):
                raw = json.dumps(value, ensure_ascii=True, allow_nan=False).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

            def host_valid(self):
                try:
                    return urlsplit(
                        "http://" + self.headers.get("Host", "")
                    ).hostname in {"127.0.0.1", "localhost", "::1"}
                except ValueError:
                    return False

            def do_GET(self):
                if not self.host_valid():
                    return self.send(400, {"error": "Invalid Host."})
                if self.path != "/health":
                    return self.send(404, {"error": "Not found."})
                self.send(200, {"service": "basisgate", "version": "0.1.0"})

            def do_POST(self):
                if not self.host_valid():
                    return self.send(400, {"error": "Invalid Host."})
                authorization = self.headers.get("Authorization", "")
                token = authorization[7:] if authorization.startswith("Bearer ") else ""
                if len(token) > 4096 or not token.isascii():
                    return self.send(401, {"error": "Unauthorized."})
                principal = api.readers.get(token)
                admin = hmac.compare_digest(token, api.admin_token)
                if principal is None and not admin:
                    return self.send(401, {"error": "Unauthorized."})
                try:
                    if self.headers.get("Transfer-Encoding"):
                        raise InvalidPolicy("Chunked input is not supported.")
                    if self.headers.get_content_type() != "application/json":
                        raise InvalidPolicy("Expected application/json.")
                    raw_length = self.headers.get("Content-Length")
                    if raw_length is None:
                        raise InvalidPolicy("Content-Length is required.")
                    length = int(raw_length)
                    if not 0 < length <= 2_000_000:
                        raise InvalidPolicy("Request exceeds body limit or is empty.")
                    self.connection.settimeout(10)
                    body = json.loads(self.rfile.read(length))
                    if not isinstance(body, dict):
                        raise InvalidPolicy("Expected a JSON object.")

                    def fields(required, optional=()):
                        if set(body) - set(required) - set(optional) or not set(
                            required
                        ) <= set(body):
                            raise InvalidPolicy("Unexpected or missing request fields.")

                    if self.path == "/v1/context":
                        if principal is None:
                            raise NotAuthorized("A reader identity is required.")
                        fields(["claim_ids", "audience"], ["ttl", "max_context_bytes"])
                        context = api.store.prepare(
                            principal,
                            body["claim_ids"],
                            audience=body["audience"],
                            ttl=body.get("ttl", 300),
                            max_context_bytes=body.get("max_context_bytes", 256_000),
                        )
                        self.send(200, context.data())
                    elif self.path == "/v1/release":
                        if principal is None:
                            raise NotAuthorized("A reader identity is required.")
                        fields(["ticket", "audience", "context_sha256"])
                        self.send(
                            200,
                            api.store.release(
                                principal,
                                body["ticket"],
                                audience=body["audience"],
                                context_sha256=body["context_sha256"],
                            ),
                        )
                    elif self.path == "/v1/grant":
                        if not admin:
                            raise NotAuthorized("Administrator required.")
                        fields(["source", "version", "principal", "allowed"])
                        epoch = api.store.set_reader(
                            Ref(body["source"], body["version"]),
                            body["principal"],
                            body["allowed"],
                        )
                        self.send(200, {"epoch": epoch})
                    elif self.path == "/v1/retire":
                        if not admin:
                            raise NotAuthorized("Administrator required.")
                        fields(["source", "version"])
                        self.send(
                            200,
                            {
                                "epoch": api.store.retire_source(
                                    Ref(body["source"], body["version"])
                                )
                            },
                        )
                    else:
                        self.send(404, {"error": "Not found."})
                except NotAuthorized as e:
                    self.send(403, {"error": str(e)})
                except CompileLimit as e:
                    self.send(422, {"error": str(e), "status": "indeterminate"})
                except Conflict as e:
                    self.send(409, {"error": str(e)})
                except (
                    BasisGateError,
                    ValueError,
                    TypeError,
                    KeyError,
                    UnicodeError,
                ) as e:
                    self.send(400, {"error": str(e)})
                except (TimeoutError, ConnectionError):
                    self.close_connection = True
                except Exception:  # noqa: BLE001 — final boundary returns no context on unexpected failure.
                    self.send(
                        500,
                        {"error": "Internal error. No context fallback is permitted."},
                    )

        return Handler

    def server(self, port=0):
        return ThreadingHTTPServer(("127.0.0.1", port), self.handler())
