from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass

from .errors import InvalidPolicy

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,127}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")


def identifier(value: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise InvalidPolicy("Identifiers must be 1–128 simple ASCII characters.")
    return value


def canonical(value) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@dataclass(frozen=True, order=True)
class Ref:
    source: str
    version: str

    def __post_init__(self):
        identifier(self.source)
        if not isinstance(self.version, str) or not _HASH.fullmatch(self.version):
            raise InvalidPolicy(
                "A source version must be its lowercase SHA-256 content digest."
            )

    def data(self) -> dict:
        return {"source": self.source, "version": self.version}


@dataclass(frozen=True)
class Expr:
    kind: str
    children: tuple[Expr, ...] = ()
    ref: Ref | None = None

    def __post_init__(self):
        if self.kind == "source":
            if not isinstance(self.ref, Ref) or self.children:
                raise InvalidPolicy(
                    "A source expression requires only a version-bound Ref."
                )
        elif (
            self.kind not in {"all", "any"}
            or self.ref is not None
            or not self.children
            or not all(isinstance(c, Expr) for c in self.children)
        ):
            raise InvalidPolicy(
                "A compound expression requires explicit all/any evidence inputs."
            )

    def data(self) -> dict:
        if self.kind == "source":
            return self.ref.data()
        return {self.kind: [child.data() for child in self.children]}

    def refs(self) -> Iterator[Ref]:
        stack = [self]
        while stack:
            expr = stack.pop()
            if expr.kind == "source":
                yield expr.ref
            else:
                stack.extend(reversed(expr.children))


def source(ref: Ref) -> Expr:
    if not isinstance(ref, Ref):
        raise InvalidPolicy("source() needs a version-bound Ref.")
    return Expr("source", ref=ref)


def _combine(kind: str, children: tuple[Expr | Ref, ...]) -> Expr:
    if not children:
        raise InvalidPolicy("Every evidence gate needs at least one input.")
    normalized = []
    for child in children:
        if isinstance(child, Ref):
            child = source(child)
        if not isinstance(child, Expr):
            raise InvalidPolicy("Gate inputs must be evidence expressions.")
        normalized.extend(child.children if child.kind == kind else (child,))
    # Canonical grouping keeps related alternatives adjacent in the default variable order.
    unique = {canonical(c.data()): c for c in normalized}
    ordered = tuple(unique[k] for k in sorted(unique))
    return ordered[0] if len(ordered) == 1 else Expr(kind, ordered)


def all_of(*children: Expr | Ref) -> Expr:
    return _combine("all", children)


def any_of(*children: Expr | Ref) -> Expr:
    return _combine("any", children)


def parse(data: dict, *, max_nodes=50_000, max_depth=64) -> Expr:
    remaining = max_nodes

    def visit(item, depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > max_depth:
            raise InvalidPolicy("Evidence expression exceeds its node/depth limit.")
        if not isinstance(item, dict):
            raise InvalidPolicy("Evidence expressions must be objects.")
        if set(item) == {"source", "version"}:
            return source(Ref(item["source"], item["version"]))
        if len(item) != 1 or next(iter(item)) not in {"all", "any"}:
            raise InvalidPolicy(
                "Use explicit all/any gates or version-bound source references."
            )
        kind = next(iter(item))
        if not isinstance(item[kind], list) or not item[kind]:
            raise InvalidPolicy("Evidence gates require a nonempty list.")
        return _combine(kind, tuple(visit(child, depth + 1) for child in item[kind]))

    return visit(data, 0)
