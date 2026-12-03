"""A ledger of posted transactions."""

from dataclasses import dataclass
from decimal import Decimal

from .money import ZERO, round_cents


@dataclass(frozen=True)
class Transaction:
    id: str
    account: str
    amount: Decimal  # positive credits the account, negative debits it
    memo: str = ""


class DuplicateTransaction(Exception):
    """A transaction id was posted twice."""


class Ledger:
    def __init__(self):
        self._transactions = {}

    def post(self, id, account, amount, memo="") -> Transaction:
        if id in self._transactions:
            raise DuplicateTransaction(id)
        transaction = Transaction(id, account, round_cents(amount), memo)
        self._transactions[id] = transaction
        return transaction

    def balance(self, account) -> Decimal:
        return sum((t.amount for t in self._transactions.values() if t.account == account), ZERO)

    def transactions(self, account=None) -> list:
        return [t for t in self._transactions.values() if account is None or t.account == account]

    def record_payment(self, invoice, payment_id) -> Transaction:
        """Post an invoice's total to the customer's receivable account."""
        return self.post(payment_id, "receivable:" + invoice.customer, invoice.total(), "invoice " + invoice.number)
