"""Invoices: line items, tax and totals."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from .money import ZERO, round_cents, to_money


@dataclass(frozen=True)
class LineItem:
    description: str
    quantity: int
    unit_price: Decimal
    tax_rate: Decimal = Decimal("0")

    def __post_init__(self):
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        object.__setattr__(self, "unit_price", to_money(self.unit_price))
        object.__setattr__(self, "tax_rate", to_money(self.tax_rate))

    def net(self) -> Decimal:
        return self.unit_price * self.quantity

    def tax(self) -> Decimal:
        return round_cents(self.net() * self.tax_rate)


@dataclass
class Invoice:
    number: str
    customer: str
    lines: list = field(default_factory=list)
    _total: Optional[Decimal] = field(default=None, repr=False, compare=False)

    def add_line(self, description, quantity, unit_price, tax_rate="0") -> LineItem:
        line = LineItem(description, quantity, unit_price, tax_rate)
        self.lines.append(line)
        self._total = None  # the cached total no longer covers every line
        return line

    def subtotal(self) -> Decimal:
        return round_cents(sum((line.net() for line in self.lines), ZERO))

    def tax_total(self) -> Decimal:
        return sum((line.tax() for line in self.lines), ZERO)

    def total(self) -> Decimal:
        if self._total is None:
            self._total = self.subtotal() + self.tax_total()
        return self._total
