FROM node:22-alpine AS builder
WORKDIR /app
COPY package.json pnpm-lock.yaml ./
RUN corepack enable && corepack prepare pnpm@10.28.2 --activate && pnpm install --frozen-lockfile
COPY . .
ARG NEXT_PUBLIC_API_PORT=8200
ENV NEXT_PUBLIC_API_PORT=${NEXT_PUBLIC_API_PORT}
RUN mkdir -p /app/public && pnpm build

FROM node:22-alpine
WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME="0.0.0.0" \
    HOME=/home/nextjs

# 비루트 실행 계정 및 캐시 디렉터리 생성 (UID/GID 10001, nextjs:nodejs)
RUN addgroup -S -g 10001 nodejs \
    && adduser -S -u 10001 -G nodejs -h /home/nextjs nextjs \
    && mkdir -p /app/.next/cache /home/nextjs \
    && chown -R 10001:10001 /app /home/nextjs

COPY --from=builder --chown=10001:10001 /app/.next/standalone ./
COPY --from=builder --chown=10001:10001 /app/.next/static ./.next/static
COPY --from=builder --chown=10001:10001 /app/public ./public

EXPOSE 3000

USER 10001:10001

CMD ["node", "server.js"]
