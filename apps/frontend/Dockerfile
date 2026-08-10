FROM node:24.18.0-alpine@sha256:a0b9bf06e4e6193cf7a0f58816cc935ff8c2a908f81e6f1a95432d679c54fbfd

WORKDIR /app

RUN npm install --global npm@12.0.1 \
    && test "$(node --version)" = "v24.18.0" \
    && test "$(npm --version)" = "12.0.1"

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
COPY --from=api_contracts . /packages/api-contracts

EXPOSE 3000

CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0"]
