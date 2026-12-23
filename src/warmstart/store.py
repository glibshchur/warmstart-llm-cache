"""The made-up store: its policies, products and customers, read from ``data/store``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

DATA = Path(__file__).parents[2] / "data"

Tier = Literal["standard", "plus"]
Split = Literal["tune", "test"]


class Record(BaseModel):
    # A misspelled field in the data fails loudly, and loaded data can't be changed by accident.
    model_config = ConfigDict(extra="forbid", frozen=True)


class Product(Record):
    id: str
    name: str
    price: int
    size: tuple[float, float, float]
    weight: float
    material: str
    colors: tuple[str, ...]
    in_stock: bool
    dishwasher: bool | None = None


class Category(Record):
    name: str
    split: Split
    kind: Literal["general", "electrical", "furniture"]
    products: tuple[Product, ...]


class Order(Record):
    id: str
    item: str
    placed: date
    status: str
    arrives: date | None = None
    refund: int | None = None
    refund_by: date | None = None


class Customer(Record):
    id: str
    name: str
    tier: Tier
    email: str
    address: str
    order: Order


@dataclass(frozen=True)
class Store:
    policies: dict[str, str]  # file name to text
    categories: tuple[Category, ...]
    customers: tuple[Customer, ...]
    today: date

    @property
    def products(self) -> dict[str, Product]:
        return {p.id: p for c in self.categories for p in c.products}


@cache
def load_store() -> Store:
    folder = DATA / "store"
    catalogue = yaml.safe_load((folder / "products.yaml").read_text())
    people = yaml.safe_load((folder / "customers.yaml").read_text())
    return Store(
        policies={p.name: p.read_text() for p in sorted((folder / "policies").glob("*.md"))},
        categories=tuple(Category.model_validate(c) for c in catalogue["categories"]),
        customers=tuple(Customer.model_validate(c) for c in people["customers"]),
        today=people["as_of"],
    )
