# Documentation site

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

When adding a page, add it to `nav` and the
`[project.plugins.llmstxt.sections]` entries in `zensical.toml`. If the page
lives outside the published globs in `scripts/docs.sh`, add it there too.
