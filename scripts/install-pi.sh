#!/usr/bin/env bash
# Install the whiteboard calendar sync on a Raspberry Pi as the systemd service wbcal.service.
#
# Run it from the repository folder, as the user the service should run as (not root):
#
#   ./scripts/install-pi.sh                     # install or update, then start if configured
#   ./scripts/install-pi.sh --from ~/wbcal-setup  # also copy .env and secrets/ from that folder
#   ./scripts/install-pi.sh --dry-run           # print what would be done, change nothing
#   ./scripts/install-pi.sh --uninstall         # stop and remove the service (keeps data)
#
# Needs Raspberry Pi OS (64-bit) based on Debian 13 "trixie" or newer: the app needs Python
# 3.12+, and picamera2 comes from apt built for the system Python, so the venv uses it with
# --system-site-packages (ADR 0009). Works with a Pi camera module or a USB webcam
# (WBCAL_FRAME_SOURCE=picamera or webcam in .env). See docs/setup/raspberry-pi.md.
set -euo pipefail

WORKDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME="wbcal"
UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"
JOURNAL_CONF="/etc/systemd/journald.conf.d/${SERVICE_NAME}.conf"
WATCHDOG="30min"
DRY_RUN=0
FROM=""
UNINSTALL=0
SKIP_OS_CHECK=0
START=1

usage() { sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --from) FROM="${2:?--from needs a folder}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    --no-start) START=0; shift ;;
    --watchdog) WATCHDOG="${2:?--watchdog needs a duration such as 30min}"; shift 2 ;;
    --skip-os-check) SKIP_OS_CHECK=1; shift ;;   # for CI and other Debian machines
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

say() { printf '\n==> %s\n' "$*"; }
run() {
  # Print a command; run it unless this is a dry run.
  printf '    $ %s\n' "$*"
  if [[ $DRY_RUN -eq 0 ]]; then "$@"; fi
}
die() { echo "error: $*" >&2; exit 1; }

SERVICE_USER="$(id -un)"
SERVICE_GROUP="$(id -gn)"
if [[ "$SERVICE_USER" == "root" && $DRY_RUN -eq 0 ]]; then
  die "run this as the user the service should run as (it uses sudo where needed), not as root"
fi

render_unit() {
  sed -e "s|@USER@|${SERVICE_USER}|g" \
      -e "s|@GROUP@|${SERVICE_GROUP}|g" \
      -e "s|@WORKDIR@|${WORKDIR}|g" \
      -e "s|@WATCHDOG@|${WATCHDOG}|g" \
      "${WORKDIR}/deploy/systemd/wbcal.service.in"
}

if [[ $UNINSTALL -eq 1 ]]; then
  say "Removing ${SERVICE_NAME}.service (data in ${WORKDIR}/data is kept)"
  run sudo systemctl disable --now "${SERVICE_NAME}.service" || true
  run sudo rm -f "$UNIT_PATH" "$JOURNAL_CONF"
  run sudo systemctl daemon-reload
  exit 0
fi

# ---------------------------------------------------------------- checks
say "Checking the system"
command -v apt-get >/dev/null || [[ $SKIP_OS_CHECK -eq 1 ]] || die "apt-get not found: this script is for Raspberry Pi OS"
command -v systemctl >/dev/null || [[ $SKIP_OS_CHECK -eq 1 ]] || die "systemd not found"
PYTHON=/usr/bin/python3
if [[ $SKIP_OS_CHECK -eq 0 ]]; then
  [[ -x $PYTHON ]] || die "$PYTHON not found"
  if ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
    die "$("$PYTHON" -V) is too old. Flash Raspberry Pi OS (64-bit) based on Debian 13 \"trixie\" or newer, which ships Python 3.13."
  fi
  [[ "$(uname -m)" == "aarch64" ]] || echo "    warning: $(uname -m) is not 64-bit ARM; the 64-bit OS is recommended"
fi
echo "    service user: ${SERVICE_USER}, folder: ${WORKDIR}"

# ---------------------------------------------------------------- packages
say "Installing system packages (picamera2 comes from apt, not PyPI; v4l-utils lists USB webcams)"
run sudo apt-get update
run sudo apt-get install -y --no-install-recommends python3-picamera2 v4l-utils python3-venv git curl ca-certificates

if ! command -v uv >/dev/null && [[ ! -x "$HOME/.local/bin/uv" ]]; then
  say "Installing uv"
  if [[ $DRY_RUN -eq 0 ]]; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
  else
    echo "    $ curl -LsSf https://astral.sh/uv/install.sh | sh"
  fi
fi
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"

# ---------------------------------------------------------------- venv
say "Creating the virtual environment with the system Python and its packages"
cd "$WORKDIR"
if [[ ! -f .venv/pyvenv.cfg ]] || ! grep -q '^include-system-site-packages = true' .venv/pyvenv.cfg; then
  run "$UV" venv --python "$PYTHON" --system-site-packages --clear .venv
fi
# The system Python only: uv must not swap in a downloaded interpreter without picamera2.
run env UV_PYTHON_PREFERENCE=only-system UV_PYTHON="$PYTHON" "$UV" sync --locked --no-dev
if [[ $DRY_RUN -eq 0 ]] && ! .venv/bin/python -c 'import picamera2' 2>/dev/null; then
  echo "    warning: picamera2 can't be imported from the venv; check 'sudo apt install python3-picamera2'"
fi

# ---------------------------------------------------------------- configuration
if [[ -n "$FROM" ]]; then
  say "Copying configuration from $FROM"
  [[ -d "$FROM" ]] || die "$FROM is not a folder"
  if [[ -f "$FROM/.env" ]]; then run install -m 600 "$FROM/.env" "$WORKDIR/.env"; fi
  if [[ -d "$FROM/secrets" ]]; then
    run install -d -m 700 "$WORKDIR/secrets"
    for f in "$FROM"/secrets/*; do
      [[ -f "$f" ]] && run install -m 600 "$f" "$WORKDIR/secrets/"
    done
  fi
fi
run mkdir -p "$WORKDIR/data/runtime"

# ---------------------------------------------------------------- camera
say "Checking the camera"
FRAME_SOURCE="webcam"   # the app's default
if [[ -f "$WORKDIR/.env" ]]; then
  FRAME_SOURCE="$(sed -n "s/^WBCAL_FRAME_SOURCE=[[:space:]]*[\"']\{0,1\}\([a-z]*\).*/\1/p" "$WORKDIR/.env" | tail -n 1)"
  FRAME_SOURCE="${FRAME_SOURCE:-webcam}"
fi
case "$FRAME_SOURCE" in
  picamera) echo "    camera: Pi camera module (WBCAL_FRAME_SOURCE=picamera)" ;;
  webcam)
    echo "    camera: USB webcam (WBCAL_FRAME_SOURCE=webcam)"
    if compgen -G "/dev/video*" >/dev/null; then
      echo "    video devices:" /dev/video*
      if [[ -d /dev/v4l/by-id ]]; then
        echo "    stable paths (usable as WBCAL_FRAME_SOURCE_ARG):"
        for link in /dev/v4l/by-id/*; do echo "      $link"; done
      fi
    else
      echo "    warning: no /dev/video* devices; plug the webcam in (check with: v4l2-ctl --list-devices)"
    fi
    ;;
  *) echo "    note: WBCAL_FRAME_SOURCE=${FRAME_SOURCE} in .env; the service will use it" ;;
esac

# ---------------------------------------------------------------- camera access
if ! id -nG "$SERVICE_USER" | grep -qw video; then
  say "Adding ${SERVICE_USER} to the video group (camera access)"
  run sudo usermod -aG video "$SERVICE_USER"
fi

# ---------------------------------------------------------------- systemd
say "Installing ${UNIT_PATH}"
if [[ $DRY_RUN -eq 1 ]]; then
  render_unit | sed 's/^/    | /'
else
  render_unit | sudo tee "$UNIT_PATH" >/dev/null
fi
say "Keeping logs across reboots (journald, capped at 200 MB)"
if [[ $DRY_RUN -eq 1 ]]; then
  echo "    | [Journal] Storage=persistent SystemMaxUse=200M -> ${JOURNAL_CONF}"
else
  sudo mkdir -p "$(dirname "$JOURNAL_CONF")"
  printf '[Journal]\nStorage=persistent\nSystemMaxUse=200M\n' | sudo tee "$JOURNAL_CONF" >/dev/null
fi
run sudo systemctl restart systemd-journald
# Makes time-sync.target wait for NTP, so the service never starts with the wrong date.
run sudo systemctl enable systemd-time-wait-sync.service
run sudo systemctl daemon-reload
run sudo systemctl enable "${SERVICE_NAME}.service"

# ---------------------------------------------------------------- start
if [[ ! -f "$WORKDIR/.env" ]]; then
  say "Installed, not started: there is no .env yet"
  echo "    Copy .env and secrets/ from the machine where you ran 'wbcal init', or rerun with"
  echo "    --from <folder>. Then: sudo systemctl start ${SERVICE_NAME}"
  exit 0
fi
run .venv/bin/wbcal doctor
if [[ $START -eq 1 ]]; then
  say "Starting ${SERVICE_NAME}"
  run sudo systemctl restart "${SERVICE_NAME}.service"
  echo "    Follow it with: journalctl -u ${SERVICE_NAME} -f    Check it with: .venv/bin/wbcal status"
fi
