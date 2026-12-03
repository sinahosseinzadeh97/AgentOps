"""A ledger of posted transactions."""

import datetime
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from .money import ZERO, round_cents


@dataclass(frozen=True)
class Transaction:
    id: str
    account: str
    amount: Decimal  # positive credits the account, negative debits it
    memo: str = ""
    date: Optional[datetime.date] = None


class DuplicateTransaction(Exception):
    """A transaction id was posted twice."""


class Ledger:
    def __init__(self):
        self._entries = []  # every transaction, in posting order
        self._by_account = {}  # account -> {transaction id: transaction}
        self._ids = set()  # every id ever posted: an id is unique across the whole ledger

    def post(self, id, account, amount, memo="", date=None) -> Transaction:
        if id in self._ids:
            raise DuplicateTransaction(id)
        transaction = Transaction(id, account, round_cents(amount), memo, date)
        self._ids.add(id)
        self._by_account.setdefault(account, {})[id] = transaction
        self._entries.append(transaction)
        return transaction

    def transfer(self, id, source, target, amount, memo="", date=None) -> tuple:
        """Move an amount from one account to another as two linked transactions."""
        amount = round_cents(amount)
        if amount <= 0:
            raise ValueError("a transfer moves a positive amount")
        debit = self.post(id + ":out", source, -amount, memo, date)
        credit = self.post(id + ":in", target, amount, memo, date)
        return debit, credit

    def balance(self, account) -> Decimal:
        return sum((t.amount for t in self._by_account.get(account, {}).values()), ZERO)

    def transactions(self, account=None) -> list:
        if account is None:
            return list(self._entries)
        return list(self._by_account.get(account, {}).values())

    def record_payment(self, invoice, payment_id, date=None) -> Transaction:
        """Post an invoice's total to the customer's receivable account."""
        return self.post(
            payment_id, "receivable:" + invoice.customer, invoice.total(), "invoice " + invoice.number, date
        )

    def pay(self, invoice, payment_id, amount, date=None) -> Transaction:
        """Record money received against an invoice."""
        return self.post(
            payment_id, "receivable:" + invoice.customer, -round_cents(amount), "payment " + invoice.number, date
        )

    def outstanding(self, invoice) -> Decimal:
        """What is still owed on an invoice: its total minus the payments recorded against it."""
        payments = (
            -t.amount
            for t in self.transactions("receivable:" + invoice.customer)
            if t.memo == "payment " + invoice.number
        )
        return invoice.total() - sum(payments, ZERO)
