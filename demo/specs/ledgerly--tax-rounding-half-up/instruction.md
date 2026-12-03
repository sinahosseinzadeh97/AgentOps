# Invoices come out one cent short on tax

An invoice with a single line, 1 x 1.25 at a 10% tax rate, reports a tax of 0.12
and a total of 1.37. Our accounting rules say a half cent rounds away from zero,
so the tax should be 0.13 and the total 1.38.

Credit lines are wrong in the other direction: a tax of -0.125 comes out as
-0.12 instead of -0.13.

Amounts that are not exactly on a half cent are correct today and must stay as
they are.

Please fix this.
