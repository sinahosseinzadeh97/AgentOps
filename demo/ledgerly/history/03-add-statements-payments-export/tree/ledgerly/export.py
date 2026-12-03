"""CSV export of ledger transactions."""

from .ledger import Ledger

HEADER = "id,account,amount,memo"


def to_csv(ledger: Ledger, account=None) -> str:
    """The header line, then one line per transaction, oldest first. Every line ends with a newline."""
    rows = [HEADER]
    for transaction in ledger.transactions(account):
        rows.append(",".join([transaction.id, transaction.account, str(transaction.amount), transaction.memo]))
    return "\n".join(rows) + "\n"
