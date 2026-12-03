import unittest
from decimal import Decimal

from ledgerly.invoice import Invoice, LineItem


class InvoiceTests(unittest.TestCase):
    def test_totals(self):
        invoice = Invoice("INV-1", "acme")
        invoice.add_line("widget", 2, "19.99", "0.20")
        invoice.add_line("manual", 1, "5.00")
        self.assertEqual(invoice.subtotal(), Decimal("44.98"))
        self.assertEqual(invoice.tax_total(), Decimal("8.00"))
        self.assertEqual(invoice.total(), Decimal("52.98"))

    def test_tax_is_rounded_per_line(self):
        invoice = Invoice("INV-2", "acme")
        invoice.add_line("a", 1, "0.33", "0.10")
        invoice.add_line("b", 1, "0.33", "0.10")
        self.assertEqual(invoice.tax_total(), Decimal("0.06"))

    def test_empty_invoice_is_zero(self):
        self.assertEqual(Invoice("INV-3", "acme").total(), Decimal("0.00"))

    def test_quantity_must_be_positive(self):
        with self.assertRaises(ValueError):
            LineItem("widget", 0, "1.00")
