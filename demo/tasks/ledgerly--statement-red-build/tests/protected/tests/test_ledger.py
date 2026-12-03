import unittest
from decimal import Decimal

from ledgerly.invoice import Invoice
from ledgerly.ledger import DuplicateTransaction, Ledger


class LedgerTests(unittest.TestCase):
    def test_balance_sums_one_account(self):
        ledger = Ledger()
        ledger.post("T1", "cash", "10.00")
        ledger.post("T2", "cash", "-2.50")
        ledger.post("T3", "bank", "99.00")
        self.assertEqual(ledger.balance("cash"), Decimal("7.50"))

    def test_duplicate_id_is_refused(self):
        ledger = Ledger()
        ledger.post("T1", "cash", "10.00")
        with self.assertRaises(DuplicateTransaction):
            ledger.post("T1", "cash", "10.00")
        self.assertEqual(ledger.balance("cash"), Decimal("10.00"))

    def test_record_payment_posts_invoice_total(self):
        invoice = Invoice("INV-1", "acme")
        invoice.add_line("widget", 2, "19.99", "0.20")
        ledger = Ledger()
        ledger.record_payment(invoice, "PAY-1")
        self.assertEqual(ledger.balance("receivable:acme"), Decimal("47.98"))
        self.assertEqual(len(ledger.transactions("receivable:acme")), 1)
