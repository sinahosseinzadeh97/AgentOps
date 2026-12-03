import unittest
from decimal import Decimal

from ledgerly.payments import split_evenly

CENT = Decimal("0.01")


class SplitRemainderTests(unittest.TestCase):
    def assert_fair(self, amount, parts):
        shares = split_evenly(amount, parts)
        self.assertEqual(len(shares), parts)
        self.assertEqual(sum(shares), Decimal(amount))
        self.assertLessEqual(max(shares) - min(shares), CENT)
        return shares

    def test_ten_in_three_parts_loses_no_cent(self):
        self.assertEqual(self.assert_fair("10.00", 3), [Decimal("3.34"), Decimal("3.33"), Decimal("3.33")])

    def test_shares_never_differ_by_more_than_a_cent(self):
        for amount, parts in (("100.00", 7), ("1.00", 6), ("0.05", 3), ("999.99", 12)):
            with self.subTest(amount=amount, parts=parts):
                self.assert_fair(amount, parts)

    def test_the_first_shares_take_the_extra_cents(self):
        self.assertEqual(split_evenly("0.05", 3), [Decimal("0.02"), Decimal("0.02"), Decimal("0.01")])

    def test_fewer_cents_than_parts(self):
        self.assertEqual(self.assert_fair("0.02", 5).count(CENT), 2)

    def test_a_refund_adds_up_too(self):
        self.assert_fair("-10.00", 3)

    def test_every_share_is_a_whole_number_of_cents(self):
        for share in split_evenly("100.00", 7):
            self.assertEqual(share, share.quantize(CENT))
