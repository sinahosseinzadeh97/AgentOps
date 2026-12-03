# The build is red: tests/test_opening_balance.py

Since the last commit, CI fails on `tests/test_opening_balance.py`. That test
reproduces a support ticket: an account held 100.00 at the end of May and received
20.00 on 1 June, and its June statement shows a balance of 140.00 after that deposit
instead of 120.00.

Please get the build green.
