import datetime
import unittest
from decimal import Decimal

from ledgerly.ledger import Ledger
from ledgerly.statement import statement

D = datetime.date


class StatementPeriodTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger()
        self.ledger.post("A", "cash", "50.00", date=D(2026, 3, 31))  # the day before April
        self.ledger.post("B", "cash", "10.00", date=D(2026, 4, 15))
        self.ledger.post("C", "cash", "-4.00", date=D(2026, 4, 30))  # the last day of April
        self.ledger.post("E", "cash", "1.00", date=D(2026, 5, 1))  # the day after April

    def april(self):
        return statement(self.ledger, "cash", D(2026, 4, 1), D(2026, 4, 30))

    def test_the_last_day_of_the_period_is_included(self):
        self.assertEqual([line.id for line in self.april()], ["B", "C"])

    def test_the_closing_balance_counts_the_last_day(self):
        self.assertEqual(self.april()[-1].balance, Decimal("56.00"))

    def test_the_days_around_the_period_are_left_out(self):
        ids = [line.id for line in self.april()]
        self.assertNotIn("A", ids)
        self.assertNotIn("E", ids)

    def test_the_first_day_of_the_period_is_still_included(self):
        lines = statement(self.ledger, "cash", D(2026, 4, 15), D(2026, 4, 20))
        self.assertEqual([line.id for line in lines], ["B"])

    def test_a_one_day_period_shows_that_day(self):
        lines = statement(self.ledger, "cash", D(2026, 4, 30), D(2026, 4, 30))
        self.assertEqual([line.id for line in lines], ["C"])
