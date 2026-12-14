# syntax=docker/dockerfile:1
ARG NODE_VERSION=22.14.0
FROM node:${NODE_VERSION}-alpine3.21 AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:${NODE_VERSION}-alpine3.21 AS build
WORKDIR /app
# Vacíos por defecto: el frontend usa /api/v1 y deriva el WS de window.location.
# Para dev local sin proxy, pasar http://localhost:8080/api/v1 y ws://localhost:8080/ws.
ARG NEXT_PUBLIC_API_URL=
ARG NEXT_PUBLIC_WS_URL=
ARG NEXT_PUBLIC_MOCK=
# On-premise images are built with NEXT_PUBLIC_LANDING_URL= (empty): the logo links to the app itself, never to our site.
# "auto" (default): landing https://mymlflow.com/office, docs https://mymlflow.com/docs/office, lessons https://learning.mymlflow.com/office
# and "switch app" https://app.mymlflow.com. Override with NEXT_PUBLIC_SITE_URL, NEXT_PUBLIC_LEARNING_URL, NEXT_PUBLIC_APP_PORTAL_URL.
ARG NEXT_PUBLIC_LANDING_URL=auto
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL NEXT_PUBLIC_WS_URL=$NEXT_PUBLIC_WS_URL NEXT_PUBLIC_MOCK=$NEXT_PUBLIC_MOCK NEXT_PUBLIC_LANDING_URL=$NEXT_PUBLIC_LANDING_URL
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:${NODE_VERSION}-alpine3.21 AS run
WORKDIR /app
ENV NODE_ENV=production PORT=3000 HOSTNAME=0.0.0.0 NEXT_TELEMETRY_DISABLED=1
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD wget -qO- http://127.0.0.1:3000/ >/dev/null || exit 1
CMD ["node", "server.js"]
