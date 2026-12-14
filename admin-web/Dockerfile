FROM node:22-alpine AS builder

WORKDIR /app

COPY package.json package-lock.json ./
COPY packages/ui/package.json ./packages/ui/package.json
COPY web/package.json ./web/package.json
COPY admin-web/package.json ./admin-web/package.json

RUN npm ci

COPY packages/ui ./packages/ui
COPY admin-web ./admin-web

ENV NEXT_TELEMETRY_DISABLED=1
RUN npm --workspace=admin-web run build

FROM node:22-alpine AS runner

WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3001

COPY --from=builder --chown=node:node /app/admin-web/.next/standalone ./admin-web/.next/standalone
COPY --from=builder --chown=node:node /app/admin-web/.next/static ./admin-web/.next/standalone/admin-web/.next/static
COPY --from=builder --chown=node:node /app/admin-web/public ./admin-web/.next/standalone/admin-web/public
COPY --from=builder --chown=node:node /app/admin-web/server.mjs ./admin-web/server.mjs
COPY --from=builder --chown=node:node /app/admin-web/src/lib/routes.mjs ./admin-web/src/lib/routes.mjs
COPY --from=builder --chown=node:node /app/packages/ui/package.json ./packages/ui/package.json
COPY --from=builder --chown=node:node /app/packages/ui/src/server ./packages/ui/src/server

RUN mkdir -p /app/node_modules/@feeliq \
    && ln -s /app/packages/ui /app/node_modules/@feeliq/ui \
    && chown -R node:node /app/node_modules /app/admin-web /app/packages \
    && chown -h node:node /app/node_modules/@feeliq/ui \
    && chown node:node /app

USER node

EXPOSE 3001

CMD ["node", "admin-web/server.mjs"]
