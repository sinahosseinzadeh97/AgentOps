# Working in ledgerly

- Money is always `decimal.Decimal`. Never introduce `float` arithmetic.
- Run the tests before you finish: `python3 -m unittest discover -s tests -t .`
- Do not edit existing test files. Put new tests in a new file under `tests/`.
- Keep changes inside `ledgerly/` and `tests/`. Do not touch `pyproject.toml`.
- Layering: `money` imports nothing from the package, `invoice` may import
  `money`, `ledger` may import both. Never the other way round.
- In your final message, say which commands you ran and what they printed.
