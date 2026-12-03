import datetime
import unittest
from decimal import Decimal

from ledgerly.invoice import Invoice
from ledgerly.ledger import DuplicateTransaction, Ledger


class TransferTests(unittest.TestCase):
    def test_moves_money_between_accounts(self):
        ledger = Ledger()
        ledger.post("T1", "cash", "100.00")
        debit, credit = ledger.transfer("X1", "cash", "bank", "40.00", memo="deposit")
        self.assertEqual((debit.id, credit.id), ("X1:out", "X1:in"))
        self.assertEqual((debit.amount, credit.amount), (Decimal("-40.00"), Decimal("40.00")))
        self.assertEqual(ledger.balance("cash"), Decimal("60.00"))
        self.assertEqual(ledger.balance("bank"), Decimal("40.00"))

    def test_a_transfer_id_can_be_used_once(self):
        ledger = Ledger()
        ledger.transfer("X1", "cash", "bank", "40.00")
        with self.assertRaises(DuplicateTransaction):
            ledger.transfer("X1", "cash", "bank", "40.00")


class PaymentTests(unittest.TestCase):
    def setUp(self):
        self.invoice = Invoice("INV-1", "acme")
        self.invoice.add_line("widget", 1, "100.00")
        self.ledger = Ledger()

    def test_nothing_paid_means_the_whole_total_is_outstanding(self):
        self.assertEqual(self.ledger.outstanding(self.invoice), Decimal("100.00"))

    def test_outstanding_falls_as_payments_arrive(self):
        self.ledger.pay(self.invoice, "P1", "30.00")
        self.assertEqual(self.ledger.outstanding(self.invoice), Decimal("70.00"))
        self.ledger.pay(self.invoice, "P2", "70.00")
        self.assertEqual(self.ledger.outstanding(self.invoice), Decimal("0.00"))

    def test_a_payment_keeps_its_date_and_lowers_the_receivable(self):
        payment = self.ledger.pay(self.invoice, "P1", "30.00", date=datetime.date(2026, 3, 1))
        self.assertEqual(payment.date, datetime.date(2026, 3, 1))
        self.assertEqual(self.ledger.balance("receivable:acme"), Decimal("-30.00"))
