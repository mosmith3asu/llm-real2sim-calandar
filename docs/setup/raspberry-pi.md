# Raspberry Pi setup (Phase 6)

> Do this last. Everything else runs on a laptop with a webcam, a video file, or synthetic
> frames. When you get here, the Pi should only be a deployment target.

## Hardware

- Raspberry Pi 4 or 5 (2 GB+ RAM), official camera module (v3 recommended for autofocus).
- A mount that sees the whole board. Nothing is attached to the board itself.
- Run `uv run wbcal calibrate` once to check the board is detected (and set a manual crop if
  not), then `uv run wbcal tune` on a short recording to pick a sensitivity.

## Install

On Raspberry Pi OS (64-bit):

```bash
sudo apt update && sudo apt install -y python3-picamera2 git
curl -LsSf https://astral.sh/uv/install.sh | sh
git clone https://github.com/mosmith3asu/llm-real2sim-calendar && cd llm-real2sim-calendar
./scripts/install-pi.sh
```

`install-pi.sh` creates the venv with `--system-site-packages` (picamera2 comes from apt, not
PyPI), runs `uv sync`, copies your `.env` and `secrets/` if present, and installs a systemd
service `wbcal.service`.

## Roll out in two steps

1. **Fake calendar soak:** `WBCAL_CALENDAR_BACKEND=memory`, run for a day, check
   `wbcal history` for phantom or missed changes and the number of Claude calls.
2. **Live:** `WBCAL_CALENDAR_BACKEND=google`, `sudo systemctl restart wbcal`.

## Operate

```bash
sudo systemctl status wbcal
journalctl -u wbcal -f
uv run wbcal history --last 10
uv run wbcal revert <run-id>
```
