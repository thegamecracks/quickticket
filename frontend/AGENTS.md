# QuickTicket Frontend

React 19 + TypeScript SPA (Rsbuild, Tailwind 4 + daisyUI), package manager `bun`.

## Verify before you finish

Record the current warnings with `bun run lint` before your first change, then
run it again at the end: the gate is exit code 0 with no new warnings.

```sh
bun run lint    # oxlint: exit 0, warnings reported
bun run test    # bun test: pure modules only
bun run build   # tsc -b && rsbuild build; must be green
```

Build errors naming missing modules (`TS2307`, or implicit-`any` on imported
callbacks) mean a stale `node_modules`: run `bun install --frozen-lockfile`
before diagnosing.

`bun test` covers pure modules; `*.test.ts` is excluded from the app tsconfig
because its `bun:test` types are not part of the build. Behaviour is verified
in the browser (`bun run dev`).

## Layout

- `src/features/<domain>/` — a domain's pages with their private components and
  types (`events`, `checkout`, `host`, `account`, `tickets`, `organizations`,
  `notifications`).
- `src/components/` — components shared across features; `src/pages/` —
  standalone pages; `src/layouts/`, `src/lib/` (API client, auth, types,
  formatting helpers), `src/styles/`.
- `src/App.tsx` registers every route — a new page is not reachable until it is
  added there.

## Conventions

- API calls go through the `api` axios instance in `src/lib/api.ts`
  (`PUBLIC_API_URL`); auth rides on cookies, so no token handling at call sites.
- Request paths mirror the backend routes (`/events`, `/events/:id`,
  `/organizations/:id`, `/venues/:id`, `/profile/@me`).
- Keep a component in its feature folder until a second feature needs it, then
  promote it to `src/components/`.
- `PUBLIC_GOOGLE_MAPS_API_KEY` / `PUBLIC_GOOGLE_MAPS_MAP_ID` configure maps.

## Deeper docs

- Testing InstantSearch / Meilisearch on frontend → [`docs/search.md`](docs/search.md).

## Library docs

- Orval: https://orval.dev/llms.txt
- TanStack Query: https://tanstack.com/query/latest/llms.txt
- daisyUI: https://daisyui.com/llms.txt
- Axios: https://axios-http.com/llms.txt
- React: https://react.dev/llms.txt
- Rsbuild: https://rsbuild.rs/llms.txt
- Rspack: https://rspack.rs/llms.txt
- Oxlint: https://oxc.rs/llms.txt
- Bun: https://bun.com/llms.txt
- Other packages: [README.md#resources](README.md#resources)
