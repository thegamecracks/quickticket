# QuickTicket web — Rsbuild SPA served by nginx.
# Built with bun (bun.lock); output dist/ copied into a tiny nginx image.
# API calls are same-origin (PUBLIC_API_URL unset at build = "/api"), routed by
# Traefik: /api/* -> api service, everything else -> this container.
FROM oven/bun:1-alpine AS build

WORKDIR /app
COPY package.json bun.lock ./
RUN --mount=type=cache,target=/root/.bun/install/cache \
    bun install --frozen-lockfile

COPY . .

# same-origin API prefix: backend mounts routes under /api, Traefik splits
# /api -> api service, everything else -> this nginx
ARG PUBLIC_API_URL=${PUBLIC_API_URL:-/api}

ARG PUBLIC_GOOGLE_MAPS_API_KEY=""
ARG PUBLIC_GOOGLE_MAPS_MAP_ID=""
RUN bun run build

FROM nginx:1.29-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
