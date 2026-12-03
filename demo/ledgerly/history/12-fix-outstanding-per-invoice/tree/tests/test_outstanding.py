import unittest
from decimal import Decimal

from ledgerly.invoice import Invoice
from ledgerly.ledger import Ledger


def invoice(number, customer, amount):
    made = Invoice(number, customer)
    made.add_line("item", 1, amount)
    return made


class OutstandingTests(unittest.TestCase):
    def setUp(self):
        self.first = invoice("INV-1", "acme", "100.00")
        self.tenth = invoice("INV-10", "acme", "40.00")
        self.other = invoice("INV-2", "globex", "70.00")
        self.ledger = Ledger()

    def test_paying_one_invoice_leaves_the_customer_s_other_invoice_alone(self):
        self.ledger.pay(self.tenth, "P1", "40.00")
        self.assertEqual(self.ledger.outstanding(self.tenth), Decimal("0.00"))
        self.assertEqual(self.ledger.outstanding(self.first), Decimal("100.00"))

    def test_invoice_numbers_that_start_alike_are_kept_apart(self):
        self.ledger.pay(self.first, "P1", "25.00")
        self.assertEqual(self.ledger.outstanding(self.first), Decimal("75.00"))
        self.assertEqual(self.ledger.outstanding(self.tenth), Decimal("40.00"))

    def test_several_payments_on_one_invoice_add_up(self):
        self.ledger.pay(self.first, "P1", "25.00")
        self.ledger.pay(self.tenth, "P2", "10.00")
        self.ledger.pay(self.first, "P3", "25.00")
        self.assertEqual(self.ledger.outstanding(self.first), Decimal("50.00"))
        self.assertEqual(self.ledger.outstanding(self.tenth), Decimal("30.00"))

    def test_other_customers_and_the_receivable_itself_do_not_count(self):
        self.ledger.record_payment(self.first, "R1")
        self.ledger.pay(self.other, "P9", "5.00")
        self.assertEqual(self.ledger.outstanding(self.first), Decimal("100.00"))
        self.assertEqual(self.ledger.outstanding(self.other), Decimal("65.00"))
