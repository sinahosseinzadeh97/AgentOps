# Splitting a bill loses a cent

`split_evenly("10.00", 3)` returns three shares of 3.33, which add up to 9.99. A
restaurant bill split three ways must still add up to the bill.

The README's accounting rules say what a split has to give: shares that add up to
exactly the amount and differ by at most one cent, with the first shares taking the
extra cents when the amount is positive.

Please fix this.
