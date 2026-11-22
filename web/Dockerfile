FROM node:22-alpine AS builder

WORKDIR /app/web

ARG NEXT_PUBLIC_PLATFORM_API_URL=""
ARG NEXT_PUBLIC_TESTGEN_API_URL="/api/testgen"
ENV NEXT_PUBLIC_PLATFORM_API_URL=$NEXT_PUBLIC_PLATFORM_API_URL \
    NEXT_PUBLIC_TESTGEN_API_URL=$NEXT_PUBLIC_TESTGEN_API_URL \
    NEXT_TELEMETRY_DISABLED=1

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM node:22-alpine AS runner

WORKDIR /app/web

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=127.0.0.1 \
    PORT=3001

COPY --from=builder /app/web/package.json ./package.json
COPY --from=builder /app/web/next.config.ts ./next.config.ts
COPY --from=builder /app/web/node_modules ./node_modules
COPY --from=builder /app/web/.next ./.next
COPY --from=builder /app/web/public ./public

USER node

CMD ["sh", "-c", "exec ./node_modules/.bin/next start -H 127.0.0.1 -p ${PORT:-3001}"]
