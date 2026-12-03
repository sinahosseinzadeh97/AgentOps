"""Account statements for a period."""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from .ledger import Ledger
from .money import ZERO


@dataclass(frozen=True)
class StatementLine:
    date: datetime.date
    id: str
    amount: Decimal
    balance: Decimal  # the account's balance after this line


def opening_balance(ledger: Ledger, account, start) -> Decimal:
    """The account's balance when the period starts: everything dated before `start`."""
    dated = (t for t in ledger.transactions(account) if t.date is not None)
    return sum((t.amount for t in dated if t.date <= start), ZERO)


def statement(ledger: Ledger, account, start, end) -> list:
    """The account's dated transactions from `start` to `end`, both days included, with a running balance."""
    balance = opening_balance(ledger, account, start)
    period = [t for t in ledger.transactions(account) if t.date is not None and start <= t.date <= end]
    lines = []
    for transaction in sorted(period, key=lambda t: (t.date, t.id)):
        balance += transaction.amount
        lines.append(StatementLine(transaction.date, transaction.id, transaction.amount, balance))
    return lines
