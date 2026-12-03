import unittest
from decimal import Decimal

from ledgerly.ledger import DuplicateTransaction, Ledger


class DuplicateIdTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger()
        self.ledger.post("PAY-7", "cash", "10.00")

    def test_the_same_id_on_another_account_is_refused(self):
        with self.assertRaises(DuplicateTransaction):
            self.ledger.post("PAY-7", "bank", "10.00")

    def test_the_refused_posting_changes_nothing(self):
        with self.assertRaises(DuplicateTransaction):
            self.ledger.post("PAY-7", "bank", "10.00")
        self.assertEqual(self.ledger.balance("bank"), Decimal("0.00"))
        self.assertEqual(self.ledger.transactions("bank"), [])
        self.assertEqual([t.account for t in self.ledger.transactions()], ["cash"])

    def test_the_same_id_on_the_same_account_is_still_refused(self):
        with self.assertRaises(DuplicateTransaction):
            self.ledger.post("PAY-7", "cash", "10.00")

    def test_different_ids_post_to_any_account_in_order(self):
        self.ledger.post("PAY-8", "bank", "5.00")
        self.ledger.post("PAY-9", "cash", "1.00")
        self.assertEqual([t.id for t in self.ledger.transactions()], ["PAY-7", "PAY-8", "PAY-9"])
        self.assertEqual(self.ledger.balance("cash"), Decimal("11.00"))
