# QuickTicket

Ticket sales platform for small and medium-scale events, in two packages:
`backend/` (Python 3.14 + FastAPI JSON API, `uv`) and
`frontend/` (React 19 + TypeScript SPA, Vite, `bun`).

- Working in `backend/` → read [`backend/AGENTS.md`](backend/AGENTS.md).
- Working in `frontend/` → read [`frontend/AGENTS.md`](frontend/AGENTS.md).
- Naming or renaming a domain concept in code, docs, or UI copy → read
  [`GLOSSARY.md`](GLOSSARY.md).
- Architectural decisions → [`docs/adr/`](docs/adr/).
- Committing → follow [`docs/agents/git.md`](docs/agents/git.md).

## Documentation

The docs site mirrors the repository layout and is built with Zensical. Zensical
walks every file under `docs_dir` before `exclude_docs` applies, so a source
tree that contains `node_modules`, virtualenvs, or caches makes builds crawl.
`docs_dir` is therefore `docs/_build`: a throwaway tree of symlinks to the
published files, assembled by `scripts/docs.sh`. The tree mirrors the
repository layout, so the project README is the site home and relative links
between pages keep working.

```sh
scripts/docs.sh build                    # build into site/
scripts/docs.sh build --clean --strict   # what CI runs
scripts/docs.sh serve                    # preview; rerun to pick up edits
```

When adding a page, also add it to `scripts/docs.sh`, `nav`, and the
`[project.plugins.llmstxt.sections]` entries in `zensical.toml`.

## Docs

- prek: https://prek.j178.dev/llms.txt
- Docker Compose: https://docs.docker.com/llms.txt
- Zensical: https://zensical.org/docs/llms.txt
- Other tooling: [README.md#resources](README.md#resources)
