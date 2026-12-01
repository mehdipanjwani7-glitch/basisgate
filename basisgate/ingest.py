"""Local, trusted ingestion. No URL fetches or model-written access policies."""

from .errors import InvalidPolicy
from .expr import all_of, any_of, parse


def ingest(store, dataset, *, replace=False):
    if not isinstance(dataset, dict) or set(dataset) != {"sources", "claims"}:
        raise InvalidPolicy("Dataset requires exactly sources and claims lists.")
    if not isinstance(dataset["sources"], list) or not isinstance(
        dataset["claims"], list
    ):
        raise InvalidPolicy("Sources and claims must be lists.")
    if len(dataset["sources"]) > 10_000 or len(dataset["claims"]) > 100_000:
        raise InvalidPolicy("Dataset exceeds the import batch limit.")
    refs = {}
    with store.batch():
        for item in dataset["sources"]:
            if (
                not isinstance(item, dict)
                or set(item) - {"id", "content", "readers", "cost"}
                or not {"id", "content", "readers"} <= set(item)
            ):
                raise InvalidPolicy("Invalid source record.")
            if item["id"] in refs:
                raise InvalidPolicy("Duplicate source id in dataset.")
            refs[item["id"]] = store.put_source(
                item["id"],
                item["content"],
                readers=item["readers"],
                cost=item.get("cost"),
            )

        def resolve(node, depth=0):
            if depth > 64 or not isinstance(node, dict):
                raise InvalidPolicy("Invalid or excessively nested import support.")
            if set(node) == {"source"}:
                if node["source"] not in refs:
                    raise InvalidPolicy(
                        "Unversioned import references must name a source in the same batch."
                    )
                return all_of(refs[node["source"]])
            if set(node) == {"source", "version"}:
                return parse(node)
            if len(node) != 1 or next(iter(node)) not in {"all", "any"}:
                raise InvalidPolicy("Use explicit all/any support gates.")
            kind = next(iter(node))
            if not isinstance(node[kind], list) or not node[kind]:
                raise InvalidPolicy("Gate inputs must be a nonempty list.")
            return (all_of if kind == "all" else any_of)(
                *(resolve(c, depth + 1) for c in node[kind])
            )

        seen = set()
        for item in dataset["claims"]:
            if (
                not isinstance(item, dict)
                or set(item) != {"id", "content", "support"}
                or item["id"] in seen
            ):
                raise InvalidPolicy(
                    "Claims need distinct ids, content and explicit support."
                )
            seen.add(item["id"])
            store.put_claim(
                item["id"], item["content"], resolve(item["support"]), replace=replace
            )
    return {
        "sources": {name: ref.data() for name, ref in refs.items()},
        "claims": len(seen),
    }
