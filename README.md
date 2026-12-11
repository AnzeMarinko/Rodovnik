# Rodovnik
Storitev za ročno in avtomatsko pripravo družinskega drevesa ter za njegov ogled

## Development

Python 3.12+ and [uv](https://docs.astral.sh/uv/) are required. Install the
project and its dependencies with `uv sync`. Kraken and its machine-learning
dependencies can require substantial disk space.

Run the checks with:

```sh
uv run ruff check .
uv run ruff format --check .
uv run basedpyright
uv run pytest
```

Local data belongs in `data/`, which is ignored by Git. Configuration is read
from environment variables prefixed with `MATRICULA_` or from a local `.env`
file; do not commit credentials or parish images.

The implementation is under development. The provenance-aware record model,
SQLite record storage, basic record matching, crop generation, and in-memory
tree reconstruction are available. GEDCOM support is limited to the subset
documented in `gedcom_io.py`; imports are not yet saved to SQLite. There is no
CLI, web interface, HTR, LLM processing, or scraper yet.

Respect Matricula Online's current access conditions and image licence before
downloading, processing, sharing, or publishing register images.
