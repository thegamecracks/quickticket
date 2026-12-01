#!/usr/bin/env bash
# Usage: ./scripts/orval.sh
set -euox pipefail
(cd ../backend && uv run quickticket openapi > ../frontend/quickticket.json)
bun install
bun run orval
