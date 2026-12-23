"""What the assistant is told: the rules, the policies and the catalogue, then the question.

The order matters. A provider can only reuse the start of a prompt, so everything shared by all
customers comes first and everything about this one comes last. Today's date is a common way to
get this wrong: at the top of the prompt, it would empty the provider's cache every night.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

from warmstart.client import ModelRequest
from warmstart.questions import number
from warmstart.store import Category, Customer, Product, load_store
from warmstart.traffic import Ask

NEEDS_RECORD = "NEEDS_RECORD"  # how the model tells us it can't answer without a record

RULES = """\
You are the support assistant for Larkmere Home, an online homeware store with a few shops.

- Answer only from the policies and catalogue below. If they don't cover it, say so and offer \
the contact options.
- Answer the question asked, in one to three plain sentences. No greeting and no sign-off.
- Each question says whether the customer is a standard or a Plus member. Give the rule for \
that membership only.
- Name the product when the question is about one.
- Only use a customer record for a question about that customer."""


RECORD_NOTE = """\
This is everything we can see for this customer. If it doesn't show what they ask about, say so \
and point them to Account > Orders. Never guess."""

# Sent only when there's no record. The first version put this in the shared rules, and the model
# went on to answer NEEDS_RECORD with the record in front of it.
NO_RECORD_NOTE = f"""\
No customer record is attached. Pick one:
- They ask how to do something, or about a rule, price, total, color or stock. Answer it. This \
includes help to cancel, change, return, exchange, report, pay for or download something, even \
for their own order.
- They ask about something that has happened or will happen to them, in any language: where it \
is, when theirs arrives, whether it went through, what they were charged or refunded, whether \
theirs still qualifies, what they bought, what we hold on them. Reply with exactly \
{NEEDS_RECORD} and nothing else, even if you could give a general answer or they also ask \
something general."""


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


@dataclass(frozen=True)
class Knowledge:
    """What the assistant knows at one moment. A new policy or catalogue makes a new one."""

    rules: str
    policies: str
    catalogue: str

    @property
    def system(self) -> str:
        return f"{self.rules}\n\n{self.policies}\n\n{self.catalogue}\n"


@cache
def load_knowledge() -> Knowledge:
    store = load_store()
    policies = "\n\n".join(text.strip() for text in store.policies.values())
    return Knowledge(RULES, policies, catalogue_text(store.categories))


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
    return "\n".join(["Customer record", *lines, RECORD_NOTE])


def request_for(ask: Ask, *, with_record: bool, knowledge: Knowledge | None = None) -> ModelRequest:
    """``with_record`` adds the customer's own details. Such a reply must never be shared."""
    parts = [f"Membership: {'Plus' if ask.tier == 'plus' else 'standard'}"]
    if with_record:
        customer = next(c for c in load_store().customers if c.id == ask.customer_id)
        parts.append(record_text(customer))
    else:
        parts.append(NO_RECORD_NOTE)
    parts.append(f"Question: {ask.text}")
    return ModelRequest((knowledge or load_knowledge()).system, "\n\n".join(parts), with_record)
