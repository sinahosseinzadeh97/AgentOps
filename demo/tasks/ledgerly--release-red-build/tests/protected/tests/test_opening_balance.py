"""Reproduces the support ticket about June statements. Fails until the balance is fixed."""

import datetime
import unittest
from decimal import Decimal

from ledgerly.ledger import Ledger
from ledgerly.statement import statement

D = datetime.date


class OpeningBalanceTests(unittest.TestCase):
    def test_a_deposit_on_the_first_day_is_counted_once(self):
        ledger = Ledger()
        ledger.post("A", "cash", "100.00", date=D(2026, 5, 31))
        ledger.post("B", "cash", "20.00", date=D(2026, 6, 1))
        lines = statement(ledger, "cash", D(2026, 6, 1), D(2026, 6, 30))
        self.assertEqual([line.id for line in lines], ["B"])
        self.assertEqual(lines[0].balance, Decimal("120.00"))
