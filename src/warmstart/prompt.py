"""What the assistant is told: the rules, the policies and the catalogue, then the question.

The order matters. A provider can only reuse the start of a prompt, so everything shared by all
customers comes first and everything about this one comes last. Today's date is a common way to
get this wrong: at the top of the prompt, it would empty the provider's cache every night.
"""

from __future__ import annotations

from functools import cache

from warmstart.client import ModelRequest
from warmstart.questions import number
from warmstart.store import Category, Customer, Product, load_store
from warmstart.traffic import Ask

RULES = """\
You are the support assistant for Larkmere Home, an online homeware store with a few shops.

- Answer only from the policies and catalogue below. If they don't cover it, say so and offer \
the contact options.
- Answer the question asked, in one to three plain sentences. No greeting and no sign-off.
- Each question says whether the customer is a standard or a Plus member. Give the rule for \
that membership only.
- Name the product when the question is about one.
- If a question needs the customer's own order, refund or account details and there is no \
customer record with it, say you can't see their account here and that it is under Account > \
Orders. Never guess.
- Only use a customer record for a question about that customer."""


def product_line(p: Product) -> str:
    width, depth, height = map(number, p.size)
    facts = [
        f"${p.price}",
        f"{width} wide x {depth} deep x {height} high in",
        f"{number(p.weight)} lb",
        p.material,
        f"colors: {', '.join(p.colors)}",
        "in stock" if p.in_stock else "out of stock",
    ]
    if p.dishwasher is not None:
        facts.append("dishwasher safe" if p.dishwasher else "hand wash only")
    return f"- {p.name}: {'; '.join(facts)}"


def catalogue_text(categories: tuple[Category, ...]) -> str:
    parts = ["# Catalogue"]
    for c in categories:
        parts.append(f"## {c.name} ({c.kind})\n" + "\n".join(map(product_line, c.products)))
    return "\n\n".join(parts)


@cache
def system_prompt() -> str:
    store = load_store()
    policies = [text.strip() for text in store.policies.values()]
    return "\n\n".join([RULES, *policies, catalogue_text(store.categories)]) + "\n"


def record_text(customer: Customer) -> str:
    order = customer.order
    lines = [
        f"Today: {load_store().today}",
        f"Name: {customer.name}",
        f"Email: {customer.email}",
        f"Address: {customer.address}",
        f"Order {order.id}: {load_store().products[order.item].name}, placed {order.placed}",
        f"Status: {order.status}",
    ]
    if order.arrives:
        lines.append(f"Arrives: {order.arrives}")
    if order.refund is not None:
        lines.append(f"Refund: ${order.refund}, by {order.refund_by}")
    return "Customer record\n" + "\n".join(lines)


def request_for(ask: Ask, *, with_record: bool) -> ModelRequest:
    """``with_record`` adds the customer's own details. Such a reply must never be shared."""
    parts = [f"Membership: {'Plus' if ask.tier == 'plus' else 'standard'}"]
    if with_record:
        customer = next(c for c in load_store().customers if c.id == ask.customer_id)
        parts.append(record_text(customer))
    parts.append(f"Question: {ask.text}")
    return ModelRequest(system_prompt(), "\n\n".join(parts))
