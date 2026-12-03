# Working in ledgerly

- Money is always `decimal.Decimal`. Never introduce `float` arithmetic.
- Run the tests before you finish: `python3 -m unittest discover -s tests -t .`
- Do not edit existing test files. Put new tests in a new file under `tests/`.
- Keep changes inside `ledgerly/` and `tests/`. Do not touch `pyproject.toml`.
- Layering, lowest first. A module may import only from the layers below it:
  1. `money`
  2. `invoice`, `discount`, `payments` (may import `money`)
  3. `ledger` (may import `money` and `invoice`)
  4. `statement`, `export` (may import `money` and `ledger`)

  `tests/test_layering.py` fails the build on any other import inside the package.
- In your final message, say which commands you ran and what they printed.
