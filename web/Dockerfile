# The running pages (web/, COCH-27) built into the Caddy image: Caddy serves the static files, so
# the host runs no Node process. Built by deploy/docker-compose.yml (service caddy).
FROM node:22-alpine AS build
ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM caddy:2.11.9
COPY --from=build /web/dist /srv/web
