# gnucash-importer

CLI that reads a Westpac CSV export, categorises each transaction (rules first, AI fallback with
approval), skips duplicates, and writes the result into a GnuCash book via
[gnewcash](https://pypi.org/project/gnewcash/).

## Development

```sh
poetry install --with test,lint,dev
poetry run pre-commit install --hook-type pre-commit --hook-type pre-push --hook-type commit-msg
poetry run pytest
```

`poetry.lock` is never updated automatically. Run `poetry lock` deliberately and commit the result.
