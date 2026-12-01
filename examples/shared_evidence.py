"""No model key or network needed. Real SQLite storage and authorization checks."""

from basisgate import StaleTicket, Store, any_of

with Store(":memory:", tenant="example-company") as store:
    a = store.put_source(
        "shipping-note",
        "Standard delivery takes two working days.",
        readers=["alice"],
        cost=2,
    )
    b = store.put_source(
        "returns-note",
        "Unused products can be returned within thirty days.",
        readers=["alice"],
        cost=2,
    )
    handbook = store.put_source(
        "published-handbook",
        "Delivery: two working days. Returns: thirty days for unused products.",
        readers=["*"],
        cost=3,
    )
    store.put_claim("delivery", "Delivery takes two working days.", any_of(a, handbook))
    store.put_claim(
        "returns",
        "Unused products have a thirty-day return period.",
        any_of(b, handbook),
    )
    context = store.prepare("alice", ["delivery", "returns"], audience="chat-1")
    print(
        "Joint cost:",
        context.cost,
        "— evidence:",
        [e["source"] for e in context.evidence],
    )
    print(
        "Release:",
        store.release(
            "alice",
            context.ticket,
            audience="chat-1",
            context_sha256=context.context_sha256,
        ),
    )
    store.set_reader(handbook, "*", False)
    try:
        store.release(
            "alice",
            context.ticket,
            audience="chat-1",
            context_sha256=context.context_sha256,
        )
    except StaleTicket as error:
        print("Old context blocked:", error)
    fresh = store.prepare("alice", ["delivery", "returns"], audience="chat-1")
    print(
        "Fresh independent basis:",
        [e["source"] for e in fresh.evidence],
        "cost:",
        fresh.cost,
    )
