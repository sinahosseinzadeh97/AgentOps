import datetime
import unittest
from decimal import Decimal

from ledgerly.ledger import Ledger
from ledgerly.statement import opening_balance, statement

D = datetime.date


class StatementTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger()
        self.ledger.post("T1", "cash", "100.00", date=D(2026, 1, 10))
        self.ledger.post("T3", "cash", "5.00", date=D(2026, 2, 20))
        self.ledger.post("T2", "cash", "-30.00", date=D(2026, 2, 5))
        self.ledger.post("T4", "cash", "1.00", date=D(2026, 3, 15))
        self.ledger.post("T5", "bank", "999.00", date=D(2026, 2, 10))
        self.ledger.post("T6", "cash", "7.00")  # no date

    def test_opening_balance_is_what_came_before(self):
        self.assertEqual(opening_balance(self.ledger, "cash", D(2026, 2, 1)), Decimal("100.00"))

    def test_lines_are_in_date_order_with_a_running_balance(self):
        lines = statement(self.ledger, "cash", D(2026, 2, 1), D(2026, 2, 28))
        self.assertEqual([line.id for line in lines], ["T2", "T3"])
        self.assertEqual([line.amount for line in lines], [Decimal("-30.00"), Decimal("5.00")])
        self.assertEqual([line.balance for line in lines], [Decimal("70.00"), Decimal("75.00")])

    def test_other_accounts_and_undated_transactions_are_left_out(self):
        ids = [line.id for line in statement(self.ledger, "cash", D(2026, 1, 1), D(2026, 12, 30))]
        self.assertEqual(ids, ["T1", "T2", "T3", "T4"])

    def test_an_empty_period_has_no_lines(self):
        self.assertEqual(statement(self.ledger, "cash", D(2025, 1, 1), D(2025, 12, 30)), [])
