FROM ghcr.io/astral-sh/uv:0.12.0@sha256:606e70c71c852d03f611b1e56a195d08648507018a7057fab82c4974c4eae105 AS uv
FROM debian:trixie-slim@sha256:3a39a0592364683e6bab97937b72cad5a8fa6dcbbee90edb3bb48c7f8e94f258 AS sqlite-build

ARG SQLITE_VERSION=3530400
ARG SQLITE_SHA256=0e9483900e92cd5de8fd48d16bf9200145a61f7fd5be542a5ac81d8a9516eb9c

RUN apt-get update \
    && apt-get install --no-install-recommends -y build-essential ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /tmp/sqlite
RUN curl --fail --silent --show-error --location \
    "https://www.sqlite.org/2026/sqlite-autoconf-${SQLITE_VERSION}.tar.gz" \
    --output sqlite.tar.gz \
    && echo "${SQLITE_SHA256}  sqlite.tar.gz" | sha256sum --check \
    && tar -xzf sqlite.tar.gz
WORKDIR /tmp/sqlite/sqlite-autoconf-${SQLITE_VERSION}
RUN ./configure --prefix=/opt/sqlite --disable-static --enable-threadsafe \
    && make -j"$(nproc)" \
    && make install

FROM python:3.14.7-slim@sha256:ce40764625a4ff50df3548277632e7f96c4e77fe75fa848aae9885476e7df5a4 AS backend-base

WORKDIR /app

COPY --from=uv /uv /uvx /bin/
COPY --from=sqlite-build /opt/sqlite/lib/ /usr/local/lib/

ENV LD_LIBRARY_PATH=/usr/local/lib \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/usr/local

RUN apt-get update \
    && apt-get install --no-install-recommends -y fonts-dejavu \
    && rm -rf /var/lib/apt/lists/*

FROM backend-base AS production

ARG TZDATA_VERSION=2026a-0+deb13u1

RUN apt-get update \
    && apt-get install --no-install-recommends -y "tzdata=${TZDATA_VERSION}" \
    && rm -rf /var/lib/apt/lists/*

COPY .python-version pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY . .
RUN uv sync --locked --no-dev \
    && groupadd --gid 10001 sims \
    && useradd --uid 10001 --gid 10001 --create-home --home-dir /nonexistent --shell /usr/sbin/nologin sims \
    && chown -R 10001:10001 /app

ENV APP_ENV=production \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM backend-base AS development

COPY .python-version pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY . .
RUN uv sync --locked --no-dev

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
