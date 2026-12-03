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
- A transaction id can be posted once, whatever the account.
- A discount is a percentage from 0 to 100. Anything else is refused with `ValueError`.
- A transfer moves a positive amount. Zero and negative amounts are refused with
  `ValueError`, and a refused transfer posts nothing.
- Splitting an amount gives shares that add up to exactly that amount and differ by at
  most one cent. For a positive amount the first shares take the extra cents.
- What is outstanding on an invoice is its total minus the payments recorded against
  that invoice. Payments for the customer's other invoices do not count.

## Statements

`statement(ledger, account, start, end)` lists the account's dated transactions from
`start` to `end`, **both days included**, oldest first, each with the running balance.
The running balance starts from `opening_balance(ledger, account, start)`: everything
dated **before** `start`. Transactions without a date never appear in a statement.

## CSV export

`to_csv(ledger)` writes one line per transaction, oldest first, after the header
`id,account,amount,memo`. Lines end with `\n`. A field that contains a comma, a double
quote or a line break is wrapped in double quotes with every inner double quote doubled
(RFC 4180). All other fields are written as they are, with no quotes.

## Tests

```
python3 -m unittest discover -s tests -t .
```
