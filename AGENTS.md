# Repository guidance

## Read first

- `README.md`: current user workflows, startup and operating limits.
- `docs/SYSTEM.md`: current architecture, data contracts and development map.
- `TODO.md`: future backlog in the agreed A–G order, with open decisions.
- `.forge/domain-knowledge.json`: canonical domain meaning; access it through
  the Forge knowledge CLI when relevant. Do not edit the JSON directly.

The manual application is implemented. Do not recreate completed task plans or
assume that backlog entries authorize implementation. Check the code and tests
before treating a description or an established model claim as working behavior.

## Language

- Communicate with the user in Slovenian.
- Keep user-facing documentation (`README.md`, `TODO.md`) and application text
  in Slovenian; historical translations are also Slovenian.
- Keep code, comments, docstrings, developer references, agent instructions and
  commit messages in English.

## Scope and publication

- Do not produce or maintain Effort estimates, or request approval for them.
  This overrides skill estimation requirements. Application token/cost estimates
  requested by the user are a separate concern.
- Never publish anything to Kaiber GitLab: code, epics, issues, tasks, comments
  and merge requests are all prohibited. Do not invoke those publication steps.
- Work is local only. Do not commit, push or publish elsewhere without explicit
  authorization. Preserve unrelated work, including mixed staged/unstaged changes.
- Future work belongs in `TODO.md`; keep its phase order, accepted boundaries
  and unresolved decisions. Do not advance to deferred automation or deployment
  merely because the backlog exists.
- Actual Linux verification is deferred until immediately before website
  integration in phase G. Do not describe it as already verified.

## Development

- Use Python 3.12+ and `uv`; keep dependencies reproducible with `uv.lock`.
- For code changes run `uv run ruff check .`, `uv run ruff format --check .`,
  `uv run basedpyright`, and `uv run pytest`.
- Use isolated temporary data for tests and browser checks. Never populate,
  reset or modify the user's actual genealogy to verify a feature.
- Keep local data and credentials out of version control, including custom data
  directories outside the default ignored `data/` directory.
- Preserve tree ownership, atomic writes, restore generation checks and source
  provenance. Register records retain parish, book, page and relative crop path.
- Never send full register pages to an external model by default. Respect
  Matricula Online access conditions and image licensing.

## Documentation maintenance

Keep these four Markdown files focused on current behavior and remaining work.
Update the existing owner document when behavior changes. Move enduring decisions
into the current system reference; remove completed backlog entries. Do not add
per-task implementation handoffs, historical verification diaries, duplicate
example indexes, archived designs or separate completed-task breakdowns.
For documentation-only changes check links and consistency; code checks are
needed when application code or dependencies change.
