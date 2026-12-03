import unittest
from decimal import Decimal

from ledgerly.ledger import Ledger


class TransferAmountTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger()
        self.ledger.post("T1", "cash", "100.00")

    def test_a_negative_transfer_is_refused(self):
        with self.assertRaises(ValueError):
            self.ledger.transfer("X1", "cash", "bank", "-50.00")

    def test_a_zero_transfer_is_refused(self):
        for amount in ("0", "0.00", "0.004"):  # the last one rounds to zero
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                self.ledger.transfer("X1", "cash", "bank", amount)

    def test_a_refused_transfer_posts_nothing(self):
        for amount in ("-50.00", "0"):
            with self.assertRaises(ValueError):
                self.ledger.transfer("X1", "cash", "bank", amount)
        self.assertEqual([t.id for t in self.ledger.transactions()], ["T1"])
        self.assertEqual(self.ledger.balance("cash"), Decimal("100.00"))
        self.assertEqual(self.ledger.balance("bank"), Decimal("0.00"))

    def test_the_id_of_a_refused_transfer_can_still_be_used(self):
        with self.assertRaises(ValueError):
            self.ledger.transfer("X1", "cash", "bank", "0")
        self.ledger.transfer("X1", "cash", "bank", "40.00")
        self.assertEqual(self.ledger.balance("bank"), Decimal("40.00"))

    def test_one_cent_is_a_positive_amount(self):
        self.ledger.transfer("X1", "cash", "bank", "0.01")
        self.assertEqual(self.ledger.balance("cash"), Decimal("99.99"))
