import csv
import io
import unittest

from ledgerly.export import HEADER, to_csv
from ledgerly.ledger import Ledger


def export(memo, account="cash"):
    ledger = Ledger()
    ledger.post("T1", account, "10.00", memo)
    return to_csv(ledger)


class ExportQuotingTests(unittest.TestCase):
    def test_a_memo_with_a_comma_is_quoted(self):
        self.assertEqual(export("rent, March"), 'id,account,amount,memo\nT1,cash,10.00,"rent, March"\n')

    def test_inner_quotes_are_doubled(self):
        self.assertEqual(export('the "blue" one'), 'id,account,amount,memo\nT1,cash,10.00,"the ""blue"" one"\n')

    def test_a_line_break_stays_inside_one_field(self):
        rows = list(csv.reader(io.StringIO(export("line one\nline two"))))
        self.assertEqual(rows, [HEADER.split(","), ["T1", "cash", "10.00", "line one\nline two"]])

    def test_an_account_name_with_a_comma_is_quoted_too(self):
        self.assertEqual(export("fee", account="cash, petty"), 'id,account,amount,memo\nT1,"cash, petty",10.00,fee\n')

    def test_every_memo_reads_back_unchanged(self):
        for memo in ("plain", "a,b", 'say "hi"', ',"', "", "two\nlines, and a comma"):
            with self.subTest(memo=memo):
                rows = list(csv.reader(io.StringIO(export(memo))))
                self.assertEqual(rows[1], ["T1", "cash", "10.00", memo])

    def test_values_that_need_no_quoting_are_written_exactly_as_before(self):
        self.assertEqual(export("opening float"), "id,account,amount,memo\nT1,cash,10.00,opening float\n")
        self.assertEqual(export(""), "id,account,amount,memo\nT1,cash,10.00,\n")

    def test_the_header_is_unchanged(self):
        self.assertEqual(HEADER, "id,account,amount,memo")
        self.assertTrue(export("x").startswith("id,account,amount,memo\n"))
