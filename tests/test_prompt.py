"""The shared part of the prompt has to be the same for everyone, and hold nobody's details."""

import pytest

from warmstart.prompt import load_knowledge, request_for
from warmstart.questions import number
from warmstart.store import load_store
from warmstart.traffic import Ask, make_traffic


def test_system_prompt_holds_every_policy_and_product():
    text = load_knowledge().system
    for policy in load_store().policies.values():
        assert policy.strip() in text
    for product in load_store().products.values():
        line = next(x for x in text.splitlines() if x.startswith(f"- {product.name}: "))
        facts = [f"${product.price};", f"{number(product.weight)} lb", product.material]
        facts += [*map(number, product.size), *product.colors]
        facts.append("; in stock" if product.in_stock else "; out of stock")
        if product.dishwasher is not None:
            facts.append("dishwasher safe" if product.dishwasher else "hand wash only")
        assert [f for f in facts if f not in line] == []


def test_system_prompt_is_the_same_for_every_request():
    stream = make_traffic(200)
    systems = {request_for(r.ask, with_record=w).system for r in stream for w in (True, False)}
    assert systems == {load_knowledge().system}


def test_system_prompt_holds_no_date_and_no_customer():
    text = load_knowledge().system
    assert str(load_store().today) not in text
    for customer in load_store().customers:
        for private in (customer.name, customer.email, customer.address, customer.order.id):
            assert private not in text


@pytest.mark.parametrize("customer", load_store().customers, ids=lambda c: c.id)
def test_record_is_sent_only_when_asked_for_and_only_this_customers(customer):
    ask = Ask("Where is my order?", customer.id, customer.tier)
    without = request_for(ask, with_record=False).prompt
    with_it = request_for(ask, with_record=True).prompt
    assert customer.email not in without and customer.order.id not in without
    assert customer.email in with_it and customer.order.id in with_it
    others = [c for c in load_store().customers if c.id != customer.id]
    assert not any(c.email in with_it or c.order.id in with_it for c in others)


def test_without_the_record_two_customers_in_a_tier_send_the_same_prompt():
    asks = [Ask("What are your hours?", c, "standard") for c in ("c01", "c02")]
    assert len({request_for(a, with_record=False) for a in asks}) == 1


def test_the_question_comes_last():
    prompt = request_for(Ask("Do you sell lamps?", "c01", "standard"), with_record=True).prompt
    assert prompt.endswith("Question: Do you sell lamps?")
