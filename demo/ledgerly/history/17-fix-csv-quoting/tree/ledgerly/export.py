"""CSV export of ledger transactions."""

import csv
import io

from .ledger import Ledger

HEADER = "id,account,amount,memo"


def to_csv(ledger: Ledger, account=None) -> str:
    """The header line, then one line per transaction, oldest first. Every line ends with a newline.

    A field that holds a comma, a double quote or a line break is quoted (RFC 4180); any
    other field is written as it is.
    """
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for transaction in ledger.transactions(account):
        writer.writerow([transaction.id, transaction.account, str(transaction.amount), transaction.memo])
    return HEADER + "\n" + out.getvalue()
