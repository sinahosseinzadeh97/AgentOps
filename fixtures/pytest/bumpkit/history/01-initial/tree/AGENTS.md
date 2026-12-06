# Working in bumpkit

- Versions are always compared as `semver.Version`, never as text.
- Run the tests before you finish: `python3 -m pytest`
- Do not edit existing test files or `tests/conftest.py`. Put new tests in a new file under `tests/`.
- Keep changes inside `bumpkit/` and `tests/`. Do not touch `pyproject.toml` or `requirements.txt`.
- In your final message, say which commands you ran and what they printed.
