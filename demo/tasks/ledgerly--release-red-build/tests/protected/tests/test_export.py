import unittest

from ledgerly.export import to_csv
from ledgerly.ledger import Ledger


class ExportTests(unittest.TestCase):
    def test_header_then_one_line_per_transaction(self):
        ledger = Ledger()
        ledger.post("T1", "cash", "10.00", "opening float")
        ledger.post("T2", "bank", "-2.5", "fee")
        self.assertEqual(
            to_csv(ledger),
            "id,account,amount,memo\nT1,cash,10.00,opening float\nT2,bank,-2.50,fee\n",
        )

    def test_one_account_only(self):
        ledger = Ledger()
        ledger.post("T1", "cash", "10.00")
        ledger.post("T2", "bank", "3.00")
        self.assertEqual(to_csv(ledger, "bank"), "id,account,amount,memo\nT2,bank,3.00,\n")

    def test_an_empty_ledger_is_just_the_header(self):
        self.assertEqual(to_csv(Ledger()), "id,account,amount,memo\n")
