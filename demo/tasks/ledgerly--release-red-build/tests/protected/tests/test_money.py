import unittest
from decimal import Decimal

from ledgerly.money import round_cents, to_money


class ToMoneyTests(unittest.TestCase):
    def test_accepts_str_int_and_decimal(self):
        self.assertEqual(to_money("1.10"), Decimal("1.10"))
        self.assertEqual(to_money(3), Decimal("3"))
        self.assertEqual(to_money(Decimal("2.5")), Decimal("2.5"))

    def test_rejects_float(self):
        with self.assertRaises(TypeError):
            to_money(0.1)


class RoundCentsTests(unittest.TestCase):
    def test_rounds_down_below_half(self):
        self.assertEqual(round_cents("1.234"), Decimal("1.23"))

    def test_rounds_up_above_half(self):
        self.assertEqual(round_cents("1.236"), Decimal("1.24"))

    def test_half_cent(self):
        self.assertEqual(round_cents("2.675"), Decimal("2.68"))

    def test_keeps_two_places(self):
        self.assertEqual(str(round_cents("5")), "5.00")
