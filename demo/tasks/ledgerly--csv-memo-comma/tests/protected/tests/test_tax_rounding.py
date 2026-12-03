import unittest
from decimal import Decimal

from ledgerly.invoice import Invoice
from ledgerly.money import round_cents


class HalfCentRoundingTests(unittest.TestCase):
    def test_half_cent_rounds_up(self):
        self.assertEqual(round_cents("0.125"), Decimal("0.13"))
        self.assertEqual(round_cents("0.105"), Decimal("0.11"))

    def test_negative_half_cent_rounds_away_from_zero(self):
        self.assertEqual(round_cents("-0.125"), Decimal("-0.13"))

    def test_invoice_tax_on_a_half_cent(self):
        invoice = Invoice("INV-1", "acme")
        invoice.add_line("widget", 1, "1.25", "0.10")
        self.assertEqual(invoice.tax_total(), Decimal("0.13"))
        self.assertEqual(invoice.total(), Decimal("1.38"))

    def test_other_values_are_unchanged(self):
        self.assertEqual(round_cents("1.234"), Decimal("1.23"))
        self.assertEqual(round_cents("2.675"), Decimal("2.68"))
