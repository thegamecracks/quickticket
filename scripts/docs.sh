#!/usr/bin/env bash
#
# Build the documentation site with Zensical.
#
# Zensical walks every file under `docs_dir` before `exclude_docs` is applied,
# so pointing `docs_dir` at the repository root makes builds crawl through
# `node_modules`, virtualenvs, and caches (a virtualenv in particular can stall
# the walk indefinitely). Instead, `docs_dir` is `docs/_build`: a throwaway
# tree of symlinks to the published subset of the repository. Mirroring the
# repository layout keeps the project README as the site home and leaves
# relative links between pages and images unchanged.
#
# Usage: scripts/docs.sh <build|serve> [arguments...]
#
# Requires bash >= 4 for `globstar`.

set -euo pipefail

if ((BASH_VERSINFO[0] < 4)); then
  printf 'error: bash >= 4 is required (globstar); found %s\n' "$BASH_VERSION" >&2
  exit 1
fi

# Resolve symlinks so the script also works when linked onto `PATH`.
script_path=$(readlink -f -- "${BASH_SOURCE[0]}")
repo_root=$(cd -- "$(dirname -- "$script_path")/.." && pwd)
build_dir=$repo_root/docs/_build

# Files that must be published, relative to the repository root. Keep this, the
# globs below, `nav`, and the llmstxt sections in zensical.toml in sync.
required_files=(
  README.md
  AGENTS.md
  GLOSSARY.md
  CODE_OF_CONDUCT.md
  backend/README.md
  backend/AGENTS.md
  frontend/README.md
  frontend/AGENTS.md
)
published_globs=(
  "docs/**/*.md"
  "backend/docs/**/*.md"
  "frontend/docs/**/*.md"
  "docs/images/**"
)
# Collection runs before the build tree is wiped, so without this the previous
# run's links would be collected as if they were sources.
excluded_globs=(
  "docs/_build/**"
)

is_excluded() {
  local path=$1 glob
  for glob in "${excluded_globs[@]}"; do
    # shellcheck disable=SC2053 # Intentional glob matching.
    if [[ $path == $glob ]]; then
      return 0
    fi
  done
  return 1
}

shopt -s globstar nullglob

files=()
for rel in "${required_files[@]}"; do
  if [[ ! -f $repo_root/$rel ]]; then
    printf 'error: missing published file: %s\n' "$rel" >&2
    exit 1
  fi
  files+=("$rel")
done

for glob in "${published_globs[@]}"; do
  # shellcheck disable=SC2206 # The globs are expanded as pathnames, not words.
  for path in "$repo_root"/$glob; do
    [[ -f $path ]] || continue
    rel=${path#"$repo_root"/}
    is_excluded "$rel" || files+=("$rel")
  done
done

# Overlapping globs (e.g. `docs/images/**` and `docs/**/*.md`) would otherwise
# make the second `ln -s` fail with "File exists".
mapfile -t files < <(printf '%s\n' "${files[@]}" | sort -u)

# Start from a clean tree so removed pages and stale symlinks cannot linger.
rm -rf -- "$build_dir"

for rel in "${files[@]}"; do
  mkdir -p -- "$(dirname -- "$build_dir/$rel")"
  ln -s -- "$repo_root/$rel" "$build_dir/$rel"
done

printf 'Linked %d files into %s\n' "${#files[@]}" "${build_dir#"$repo_root"/}"

cd -- "$repo_root"
exec uv run zensical "$@"
