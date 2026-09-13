FROM debian:trixie-slim@sha256:3a39a0592364683e6bab97937b72cad5a8fa6dcbbee90edb3bb48c7f8e94f258

ARG AVAHI_VERSION=0.8-16

RUN apt-get update \
    && apt-get install --no-install-recommends -y "avahi-daemon=${AVAHI_VERSION}" \
    && rm -rf /var/lib/apt/lists/*

COPY avahi-daemon.conf /usr/local/share/avahi-daemon.conf.template
COPY hosts.template /usr/local/share/hosts.template

RUN cat <<'EOF' > /usr/local/bin/legacy-mdns
#!/bin/sh
set -eu

: "${SIMS_EXPECTED_LAN_IP:?SIMS_EXPECTED_LAN_IP is required}"
: "${SIMS_LEGACY_HOST:?SIMS_LEGACY_HOST is required}"
: "${SIMS_LAN_INTERFACE:?SIMS_LAN_INTERFACE is required}"

case "${SIMS_EXPECTED_LAN_IP}" in
    *[!0-9A-Fa-f:.]*|"") echo "invalid expected LAN address" >&2; exit 2 ;;
esac
case "${SIMS_LEGACY_HOST}" in
    *[!A-Za-z0-9.-]*|"") echo "invalid legacy host" >&2; exit 2 ;;
esac
case "${SIMS_LAN_INTERFACE}" in
    *[!A-Za-z0-9_.-]*|"") echo "invalid LAN interface" >&2; exit 2 ;;
esac

mkdir -p /run/avahi-daemon
chown avahi:avahi /run/avahi-daemon
mkdir -p /etc/avahi
sed \
    -e "s|\${SIMS_LAN_INTERFACE}|${SIMS_LAN_INTERFACE}|g" \
    /usr/local/share/avahi-daemon.conf.template > /etc/avahi/avahi-daemon.conf
sed \
    -e "s|\${SIMS_EXPECTED_LAN_IP}|${SIMS_EXPECTED_LAN_IP}|g" \
    -e "s|\${SIMS_LEGACY_HOST}|${SIMS_LEGACY_HOST}|g" \
    /usr/local/share/hosts.template > /etc/avahi/hosts

exec avahi-daemon --no-chroot --syslog --file=/etc/avahi/avahi-daemon.conf
EOF
RUN chmod 0755 /usr/local/bin/legacy-mdns

ENTRYPOINT ["/usr/local/bin/legacy-mdns"]
