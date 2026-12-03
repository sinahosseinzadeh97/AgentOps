import unittest
from decimal import Decimal

from ledgerly.invoice import Invoice
from ledgerly.ledger import Ledger


class InvoiceTotalUpdateTests(unittest.TestCase):
    def setUp(self):
        self.invoice = Invoice("INV-1", "acme")
        self.invoice.add_line("widget", 1, "10.00", "0.20")

    def test_a_line_added_after_reading_the_total_is_counted(self):
        self.assertEqual(self.invoice.total(), Decimal("12.00"))
        self.invoice.add_line("gadget", 2, "5.00", "0.20")
        self.assertEqual(self.invoice.total(), Decimal("24.00"))

    def test_the_total_keeps_up_with_every_new_line(self):
        self.invoice.total()
        self.invoice.add_line("gadget", 1, "1.00", "0.10")
        self.assertEqual(self.invoice.total(), Decimal("13.10"))
        self.invoice.add_line("manual", 1, "4.00")
        self.assertEqual(self.invoice.total(), Decimal("17.10"))

    def test_a_receivable_posted_after_a_late_line_is_for_the_full_amount(self):
        self.invoice.total()
        self.invoice.add_line("gadget", 2, "5.00", "0.20")
        posted = Ledger().record_payment(self.invoice, "R1")
        self.assertEqual(posted.amount, Decimal("24.00"))

    def test_an_unchanged_invoice_reports_the_same_total_each_time(self):
        self.assertEqual(self.invoice.total(), self.invoice.total())
        self.assertEqual(self.invoice.total(), Decimal("12.00"))
