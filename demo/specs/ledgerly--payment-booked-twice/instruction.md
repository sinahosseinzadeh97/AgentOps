# One payment was booked twice

Payment `PAY-7` was posted to `cash` and later, by mistake, to `bank`. The ledger
accepted both, so the money was counted twice.

Until the ledger was reorganised in May, the second posting raised
`DuplicateTransaction`. Callers rely on that exception, so please make the ledger
raise it again.

Balances, and the order in which `transactions()` lists what was posted, must not
change.
