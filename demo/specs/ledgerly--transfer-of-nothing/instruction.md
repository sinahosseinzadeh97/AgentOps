# A transfer of -50 moved money the wrong way

A transfer of -50.00 from `cash` to `bank` took 50.00 out of `bank` and put it into
`cash`. A transfer of 0 is accepted as well and leaves two empty transactions in the
ledger.

The README says a transfer moves a positive amount, that anything else is refused
with `ValueError`, and that a refused transfer posts nothing at all.

Please fix this.
