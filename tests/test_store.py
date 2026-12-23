from itertools import combinations

from warmstart.store import load_store

STORE = load_store()


def test_product_names_and_ids_are_unique():
    products = [p for c in STORE.categories for p in c.products]
    assert len({p.id for p in products}) == len({p.name for p in products}) == len(products)


def test_every_order_is_for_a_real_product():
    assert {c.order.item for c in STORE.customers} <= STORE.products.keys()


def test_refunds_match_the_catalogue_price():
    for c in STORE.customers:
        if c.order.refund is not None:
            assert c.order.refund == STORE.products[c.order.item].price


def test_same_tier_customers_need_different_answers():
    # The leak this project has to prevent: same tier, same words, different right answer.
    for a, b in combinations(STORE.customers, 2):
        if a.tier == b.tier:
            assert (a.order.item, a.order.arrives) != (b.order.item, b.order.arrives)
            assert a.address != b.address


def test_both_tiers_have_customers_waiting_for_a_parcel_and_a_refund():
    for tier in ("standard", "plus"):
        orders = [c.order for c in STORE.customers if c.tier == tier]
        assert sum("refund" in o.status for o in orders) >= 2
        assert sum(o.arrives is not None and o.arrives >= STORE.today for o in orders) >= 2
