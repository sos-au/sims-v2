FROM node:24.18.0-alpine@sha256:a0b9bf06e4e6193cf7a0f58816cc935ff8c2a908f81e6f1a95432d679c54fbfd AS frontend-base

WORKDIR /app

RUN npm install --global npm@12.0.1 \
    && test "$(node --version)" = "v24.18.0" \
    && test "$(npm --version)" = "12.0.1"

FROM frontend-base AS production-build

ARG NEXT_PUBLIC_API_URL
ARG NEXT_PUBLIC_APP_ORIGIN
ARG NEXT_PUBLIC_LEGACY_HOST
# The sidebar version label reads these during `next build`, so they have to be
# present here rather than at run time. Unset, the label reads "vdev / local".
ARG NEXT_PUBLIC_APP_VERSION
ARG NEXT_PUBLIC_BUILD_ID
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL} \
    NEXT_PUBLIC_APP_ORIGIN=${NEXT_PUBLIC_APP_ORIGIN} \
    NEXT_PUBLIC_LEGACY_HOST=${NEXT_PUBLIC_LEGACY_HOST} \
    NEXT_PUBLIC_APP_VERSION=${NEXT_PUBLIC_APP_VERSION} \
    NEXT_PUBLIC_BUILD_ID=${NEXT_PUBLIC_BUILD_ID} \
    NODE_ENV=production

COPY package.json package-lock.json ./
RUN npm ci --include=dev

COPY . .
COPY --from=api_contracts . /packages/api-contracts
RUN npm run build

FROM node:24.18.0-alpine@sha256:a0b9bf06e4e6193cf7a0f58816cc935ff8c2a908f81e6f1a95432d679c54fbfd AS production

WORKDIR /app

RUN addgroup -S -g 10001 sims \
    && adduser -S -D -H -u 10001 -G sims sims

ENV NODE_ENV=production \
    HOSTNAME=0.0.0.0 \
    PORT=3000

COPY --from=production-build --chown=10001:10001 /app/public ./public
COPY --from=production-build --chown=10001:10001 /app/.next/standalone ./
COPY --from=production-build --chown=10001:10001 /app/.next/static ./.next/static

USER 10001:10001
EXPOSE 3000
CMD ["node", "server.js"]

FROM frontend-base AS development

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
COPY --from=api_contracts . /packages/api-contracts

EXPOSE 3000
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0"]
