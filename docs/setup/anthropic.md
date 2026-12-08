# Connect the Claude API

You need a Claude Console account (separate from a claude.ai chat subscription) with billing set
up. Running the default test suite needs none of this.

## Option A: browser sign-in (recommended on your own machine)

```bash
ant auth login     # opens a browser; no key to copy or store
ant auth status    # confirm an (active) credential
```

The Anthropic Python SDK picks this up automatically. Leave `ANTHROPIC_API_KEY` empty.

## Option B: API key (Raspberry Pi, CI, servers)

1. Create a key at <https://platform.claude.com> under **API keys**.
2. Put it in `.env` as `ANTHROPIC_API_KEY=...` (git-ignored), or in your CI secret store.

If both are present, the API key wins.

## What it costs

The eval report in `docs/evals/` lists measured cost per board read for each model. With
change detection, the Pi only calls Claude when the board actually changes, and
`WBCAL_MAX_CALLS_PER_DAY` caps the worst case. `uv run wbcal doctor --cost` estimates monthly
spend from your settings.

## Check it works

```bash
uv run wbcal extract tests/data/real/sample_board_2026-11.jpg   # one live read (about $0.01), prints the events
```
