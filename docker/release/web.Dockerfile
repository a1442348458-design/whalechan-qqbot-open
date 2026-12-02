FROM node:22-bookworm-slim AS build

WORKDIR /web
ENV HUSKY=0
COPY frontend/web/package.json frontend/web/pnpm-lock.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile
COPY frontend/web/ ./
ENV VITE_APP_ENV=prod \
    VITE_BASE_URL=/ \
    VITE_APP_WS_ENDPOINT="" \
    VITE_DROP_CONSOLE=true
# Vite generates the declarations consumed by vue-tsc on a clean checkout.
RUN pnpm build:prod && pnpm exec vue-tsc --noEmit

FROM nginx:alpine

COPY docker/release/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist/ /usr/share/nginx/html/
