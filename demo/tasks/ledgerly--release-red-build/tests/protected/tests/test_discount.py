import unittest
from decimal import Decimal

from ledgerly.discount import apply_discount


class DiscountTests(unittest.TestCase):
    def test_takes_a_percentage_off(self):
        self.assertEqual(apply_discount("200.00", 10), Decimal("180.00"))
        self.assertEqual(apply_discount("19.99", "12.5"), Decimal("17.49"))

    def test_nothing_and_everything(self):
        self.assertEqual(apply_discount("80.00", 0), Decimal("80.00"))
        self.assertEqual(apply_discount("80.00", 100), Decimal("0.00"))

    def test_result_is_rounded_to_cents(self):
        self.assertEqual(str(apply_discount("0.99", 33)), "0.66")
