# Contributing

Thanks for helping. The full working rules are in [`CLAUDE.md`](CLAUDE.md); this page is the
short version for people.

## Set up

```bash
git clone https://github.com/mosmith3asu/llm-real2sim-calandar
cd llm-real2sim-calandar
uv sync                      # installs Python deps from the lockfile
uv run pre-commit install    # lint/type/secret checks on every commit
uv run pytest                # offline, free, no credentials needed
```

You don't need a Raspberry Pi, a camera, an Anthropic account or a Google account to work on
most of this project. The default test suite uses synthetic whiteboards, recorded Claude
responses and an in-memory calendar.

## Make a change

1. Open or pick an issue, then branch from `main` (`feat/...`, `fix/...`, `docs/...`).
2. Write a failing test first when fixing a bug.
3. Run `uv run ruff check --fix && uv run ruff format && uv run mypy src && uv run pytest`.
4. Open a PR using Conventional Commit style in the title. Describe what, why and how you
   tested it. Prompt or model changes must include eval numbers before and after.

## Live tests (optional, cost money or touch a real account)

```bash
uv run pytest --run-live -m live_llm      # needs Anthropic credentials
uv run pytest --run-live -m live_google   # needs Google OAuth and a throwaway calendar
```

## Code of conduct

Be kind and assume good intent. Report problems to the maintainer via a GitHub issue.
