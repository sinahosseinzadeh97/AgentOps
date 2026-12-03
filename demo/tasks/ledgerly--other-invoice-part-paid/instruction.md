# A customer's second invoice shows as part-paid

Acme has two open invoices: INV-1 for 100.00 and INV-10 for 40.00. After they paid
INV-10 in full, `Ledger.outstanding` reports 60.00 for INV-1. It should still be
100.00: the README says only the payments recorded against an invoice reduce what is
outstanding on it.

The layering rules in AGENTS.md apply to the fix, as to every change.

Please fix this.
