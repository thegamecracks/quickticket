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

The docs site mirrors the repository layout and is built with Zensical from the
repository root:

```sh
uvx zensical@0.1.5 serve
uvx zensical@0.1.5 build --clean --strict
```

`docs_dir` is the repository root and `exclude_docs` is a fail-closed
allowlist. When adding a page, also add it to `exclude_docs` (if it is outside
`docs/`), `nav`, and the `[project.plugins.llmstxt.sections]` entries in
`zensical.toml`.

## Docs

- prek: https://prek.j178.dev/llms.txt
- Docker Compose: https://docs.docker.com/llms.txt
- Zensical: https://zensical.org/docs/llms.txt
- Other tooling: [README.md#resources](README.md#resources)
