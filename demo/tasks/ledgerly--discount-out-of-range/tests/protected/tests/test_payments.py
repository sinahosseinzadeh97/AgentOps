import unittest
from decimal import Decimal

from ledgerly.payments import split_evenly


class SplitEvenlyTests(unittest.TestCase):
    def test_exact_split(self):
        self.assertEqual(split_evenly("10.00", 4), [Decimal("2.50")] * 4)

    def test_one_part_is_the_whole_amount(self):
        self.assertEqual(split_evenly("7.31", 1), [Decimal("7.31")])

    def test_parts_must_be_positive(self):
        for parts in (0, -2):
            with self.assertRaises(ValueError):
                split_evenly("10.00", parts)
