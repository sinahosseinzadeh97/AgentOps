import datetime
import unittest
from decimal import Decimal

from ledgerly.ledger import Ledger
from ledgerly.statement import opening_balance, statement

D = datetime.date


class StatementOpeningTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger()
        self.ledger.post("A", "cash", "100.00", date=D(2026, 5, 31))
        self.ledger.post("B", "cash", "20.00", date=D(2026, 6, 1))
        self.ledger.post("C", "cash", "-5.00", date=D(2026, 6, 1))
        self.ledger.post("E", "cash", "1.00", date=D(2026, 6, 2))

    def test_the_opening_balance_stops_the_day_before_the_period(self):
        self.assertEqual(opening_balance(self.ledger, "cash", D(2026, 6, 1)), Decimal("100.00"))

    def test_nothing_is_open_before_the_first_transaction(self):
        self.assertEqual(opening_balance(self.ledger, "cash", D(2026, 5, 31)), Decimal("0.00"))

    def test_first_day_transactions_are_counted_once_in_the_running_balance(self):
        lines = statement(self.ledger, "cash", D(2026, 6, 1), D(2026, 6, 30))
        self.assertEqual([line.id for line in lines], ["B", "C", "E"])
        self.assertEqual([line.balance for line in lines], [Decimal("120.00"), Decimal("115.00"), Decimal("116.00")])

    def test_the_closing_balance_matches_the_ledger(self):
        lines = statement(self.ledger, "cash", D(2026, 6, 1), D(2026, 6, 30))
        self.assertEqual(lines[-1].balance, self.ledger.balance("cash"))
