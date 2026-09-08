FROM caddy:2.11.4-builder@sha256:b8f9c720f13f64c13dd42db28e8f38a3fab54c11fce4d93bda26d710c448dcfd AS builder

ARG CADDY_VERSION=2.11.4
ARG CLOUDFLARE_MODULE_VERSION=v0.2.4
ARG CLOUDFLARE_MODULE_COMMIT=a8737d095ad5a48ca031cea6ab704057dbc2d250

RUN xcaddy build "v${CADDY_VERSION}" \
    --with "github.com/caddy-dns/cloudflare@${CLOUDFLARE_MODULE_COMMIT}" \
    && test -x /usr/bin/caddy

FROM caddy:2.11.4@sha256:df7f1c2fb114453b951de51a98efc010db1655a92c2e86be6706714e2417a78d

COPY --from=builder /usr/bin/caddy /usr/bin/caddy

RUN mkdir -p /data /config /etc/caddy \
    && chown -R 10001:10001 /data /config /etc/caddy

USER 10001:10001
