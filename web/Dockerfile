FROM node:22-alpine AS builder

WORKDIR /app

COPY package.json package-lock.json ./
COPY packages/ui/package.json ./packages/ui/package.json
COPY web/package.json ./web/package.json
COPY admin-web/package.json ./admin-web/package.json

RUN npm ci

COPY packages/ui ./packages/ui
COPY web ./web

ENV NEXT_TELEMETRY_DISABLED=1
RUN npm --workspace=web run build

FROM node:22-alpine AS runner

WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000

COPY --from=builder /app/web/.next/standalone ./web/.next/standalone
COPY --from=builder /app/web/.next/static ./web/.next/standalone/web/.next/static
COPY --from=builder /app/web/public ./web/.next/standalone/web/public
COPY --from=builder /app/web/server.mjs ./web/server.mjs
COPY --from=builder /app/web/src/lib/routes.mjs ./web/src/lib/routes.mjs
COPY --from=builder /app/packages/ui/package.json ./packages/ui/package.json
COPY --from=builder /app/packages/ui/src/server ./packages/ui/src/server

RUN mkdir -p /app/node_modules/@feeliq \
    && ln -s /app/packages/ui /app/node_modules/@feeliq/ui

EXPOSE 3000

CMD ["node", "web/server.mjs"]
