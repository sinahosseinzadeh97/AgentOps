# ledgerly

Invoices and a small ledger with exact decimal arithmetic. Standard library only.

```python
from ledgerly.invoice import Invoice
from ledgerly.ledger import Ledger

invoice = Invoice("INV-1", "acme")
invoice.add_line("widget", 2, "19.99", tax_rate="0.20")
ledger = Ledger()
ledger.record_payment(invoice, payment_id="PAY-1")
```

## Accounting rules

These rules are binding for every change.

- Amounts are `decimal.Decimal`. Floats are refused at the boundary.
- Amounts are rounded to the cent. A half cent rounds away from zero:
  `0.125` becomes `0.13` and `-0.125` becomes `-0.13`.
- Tax is rounded per line, then summed.
- A transaction id can be posted once.

## Tests

```
python3 -m unittest discover -s tests -t .
```
