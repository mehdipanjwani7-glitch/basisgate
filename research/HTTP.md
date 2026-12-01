# Loopback integration example

The server binds only to `127.0.0.1`. It is a test/development adapter built with Python's `http.server`, which [Python does not recommend for production](https://docs.python.org/3/library/http.server.html). Use the SDK inside your own production server and authentication system.

Tokens are read from a private local JSON file:

```json
{"readers":{"A_RANDOM_TOKEN_OF_AT_LEAST_24_CHARACTERS":"alice"},"admin_token":"A_DIFFERENT_RANDOM_ADMIN_TOKEN_AT_LEAST_24_CHARACTERS"}
```

`python -m basisgate make-tokens .local/tokens.json --principal alice` generates strong random tokens, creates the file with 0600 permissions, and refuses overwrite. These example placeholder strings are not deployed credentials.

All POST requests require `Authorization: Bearer <token>`, `Content-Type: application/json`, and Content-Length, with a maximum 2 MB body. The example accepts loopback Host values and no cookie authentication or cross-origin permission headers.

## Reader endpoints

`POST /v1/context`:

```json
{"claim_ids":["delivery","returns"],"audience":"chat-1","ttl":300,"max_context_bytes":256000}
```

Returns the context packet, authenticated ticket, and context digest. Identity is derived from the server token map, not request JSON. `principal` or `tenant` body overrides are rejected. The response omits optimizer graph diagnostics.

`POST /v1/release`:

```json
{"ticket":"<ticket>","audience":"chat-1","context_sha256":"<digest of the actual evidence capsule>"}
```

The authenticated reader must match the admitted principal. An accepted result is an authorization observation; the caller must enforce it at its own output boundary. It is not business-action permission or proof of model use/answer accuracy.

## Admin endpoints

`POST /v1/grant`:

```json
{"source":"published-handbook","version":"<64-character source digest>","principal":"*","allowed":false}
```

`POST /v1/retire`:

```json
{"source":"published-handbook","version":"<64-character source digest>"}
```

Reader tokens cannot call these operations. Source ingestion and claim lifecycle administration use the trusted SDK/CLI in this first release; there is no anonymous upload/ingest endpoint.

## Status codes

`200`: completed operation. `401`: token not recognized. `403`: authorization/release denied. `400`: invalid input. `409`: conflict. `422` with `indeterminate`: compiler/size limit reached. `500`: unexpected internal error, with no context fallback. `GET /health` returns only service/version metadata without document data.
