# Development guidance

- Use Python 3.12 or newer and manage the environment with `uv`.
- Run `uv run ruff check .`, `uv run ruff format --check .`,
  `uv run basedpyright`, and `uv run pytest` when making changes.
- Keep code, comments, and developer documentation in English; user-facing
  application text and historical translations must be Slovenian.
- Keep local data and credentials out of version control. Preserve the parish,
  book, page, and relative crop path whenever handling a vital record.
- Do not send full register pages to an external model by default. Respect
  Matricula Online's access conditions and image licence.
