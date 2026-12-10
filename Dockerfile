# syntax=docker/dockerfile:1
# Multi-arch image (linux/amd64, linux/arm64) for `wbcal run`: an alternative to the systemd
# install on a Raspberry Pi (docs/setup/raspberry-pi.md, "Docker"; ADR 0009).
#
# The base is Debian 13 "trixie" with its own Python 3.13, the same as Raspberry Pi OS, because
# picamera2 and the libcamera bindings come from Raspberry Pi's apt archive built for that
# Python. On arm64 they are installed and the venv sees them (--system-site-packages); on amd64
# there is no Pi camera, so use WBCAL_FRAME_SOURCE=webcam, video or images. A USB webcam
# (WBCAL_FRAME_SOURCE=webcam) works on both through OpenCV's V4L2 support.

ARG DEBIAN=trixie

FROM debian:${DEBIAN}-slim AS base
ARG DEBIAN
ARG TARGETARCH
ENV DEBIAN_FRONTEND=noninteractive
# Raspberry Pi's apt archive (arm64 only): its old published key has a SHA-1 binding that
# trixie's default verifier (sqv) rejects since 2026-02. So the first update uses gpgv, which
# still checks the signatures, only to install raspberrypi-archive-keyring; everything after
# that is verified by sqv against the keyring package's current key.
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates curl gnupg gpgv \
 && if [ "$TARGETARCH" = "arm64" ]; then \
      curl -fsSL https://archive.raspberrypi.com/debian/raspberrypi.gpg.key \
        | gpg --dearmor -o /tmp/raspberrypi-bootstrap.gpg \
   &&   gpg --show-keys --with-colons /tmp/raspberrypi-bootstrap.gpg | grep -q 82B129927FA3303E \
   &&   echo "deb [signed-by=/tmp/raspberrypi-bootstrap.gpg] http://archive.raspberrypi.com/debian/ ${DEBIAN} main" \
          > /etc/apt/sources.list.d/raspberrypi.list \
   &&   apt-get -o APT::Key::GPGVCommand=/usr/bin/gpgv update \
   &&   apt-get install -y --no-install-recommends raspberrypi-archive-keyring \
   &&   keyring="$(ls /usr/share/keyrings/raspberrypi-archive-keyring.pgp /usr/share/keyrings/raspberrypi-archive-keyring.gpg 2>/dev/null | head -n1)" \
   &&   test -n "$keyring" \
   &&   echo "deb [signed-by=${keyring}] http://archive.raspberrypi.com/debian/ ${DEBIAN} main" \
          > /etc/apt/sources.list.d/raspberrypi.list \
   &&   rm /tmp/raspberrypi-bootstrap.gpg \
   &&   apt-get update \
   &&   apt-get install -y --no-install-recommends python3-picamera2; \
    fi \
 && apt-get purge -y gnupg && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*

# ---------------------------------------------------------------- build the venv
FROM base AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /bin/uv
ENV UV_PYTHON=/usr/bin/python3 \
    UV_PYTHON_PREFERENCE=only-system \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /app
RUN uv venv --system-site-packages /app/.venv
# Dependencies first (cached while only the code changes), then the project itself.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

# ---------------------------------------------------------------- runtime
FROM base AS runtime
LABEL org.opencontainers.image.source="https://github.com/mosmith3asu/llm-real2sim-calendar" \
      org.opencontainers.image.description="Keep Google Calendar in sync with a hand-drawn whiteboard calendar" \
      org.opencontainers.image.licenses="MIT"
# The app's own user; "video" gives it the camera devices passed in with --device.
RUN useradd --create-home --uid 1000 --groups video wbcal
COPY --from=build --chown=wbcal:wbcal /app/.venv /app/.venv
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    WBCAL_LOG_FORMAT=json \
    WBCAL_STATE_DIR=/app/data/runtime \
    WBCAL_GOOGLE_CLIENT_SECRETS=/app/secrets/credentials.json \
    WBCAL_GOOGLE_TOKEN_FILE=/app/secrets/token.json
RUN mkdir -p /app/data/runtime /app/secrets && chown -R wbcal:wbcal /app/data /app/secrets
USER wbcal
# Mount .env at /app/.env, secrets/ at /app/secrets and a volume at /app/data (compose.yaml).
VOLUME ["/app/data"]
HEALTHCHECK --interval=2m --timeout=20s --start-period=5m --retries=2 CMD ["wbcal", "health"]
ENTRYPOINT ["wbcal"]
CMD ["run"]
