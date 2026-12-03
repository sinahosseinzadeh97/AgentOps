import unittest
from decimal import Decimal

from ledgerly.discount import apply_discount


class DiscountRangeTests(unittest.TestCase):
    def test_more_than_everything_is_refused(self):
        for percent in ("100.01", 101, 150, "1000"):
            with self.subTest(percent=percent), self.assertRaises(ValueError):
                apply_discount("80.00", percent)

    def test_a_negative_discount_is_refused(self):
        for percent in (-1, "-0.01", Decimal("-50")):
            with self.subTest(percent=percent), self.assertRaises(ValueError):
                apply_discount("80.00", percent)

    def test_both_ends_of_the_range_are_allowed(self):
        self.assertEqual(apply_discount("80.00", 0), Decimal("80.00"))
        self.assertEqual(apply_discount("80.00", 100), Decimal("0.00"))

    def test_a_discount_just_inside_the_range_still_applies(self):
        self.assertEqual(apply_discount("80.00", "99.99"), Decimal("0.01"))
        self.assertEqual(apply_discount("80.00", "0.01"), Decimal("79.99"))
