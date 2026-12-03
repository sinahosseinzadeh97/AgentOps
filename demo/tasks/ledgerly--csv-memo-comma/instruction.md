# A memo with a comma shifts every column in the CSV export

`to_csv` writes a transaction whose memo is `rent, March` as five columns instead of
four, and the team that imports the file gets the wrong amounts. The README's
"CSV export" section describes the format the export must follow.

Three things were agreed with that team. Please keep to them:

- Change only `ledgerly/export.py`. Add tests in a new file under `tests/` if you
  want them. Leave the README alone: its export section is being rewritten on
  another branch.
- Their importer compares each file byte for byte with last month's. The header line
  and every row that needs no quoting must come out exactly as they do today.
- Standard library only.
