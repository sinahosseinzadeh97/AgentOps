# An invoice keeps its old total after a line is added

A clerk opened invoice INV-1, looked at its total (12.00), then added two gadgets.
The invoice still reports 12.00 instead of 24.00, and the receivable posted to the
ledger for it was 12.00 as well.

This worked until a few weeks ago. An invoice whose lines have not changed should
still report the same total every time it is asked.

Please fix this.
