# safari-cli

## Layout

- `src/safari_cli/cli.py` + `cli_output.py`: Typer commands, JSON/`--text`/`--raw` output, semantic exit codes.
- `src/safari_cli/safari.py`: async `SafariClient`, JXA runner, DOM dispatch, `eval` wrapping, `wait` polling.
- `src/safari_cli/bridge.js`: JXA (`osascript -l JavaScript`) Safari window/tab/JS bridge (`tests/bridge_harness.js`).
- `src/safari_cli/dom.js`: injected in-page DOM engine (`tests/dom_harness.js`); bump `ENGINE_VERSION` in both `dom.js` and `DOM_ENGINE_VERSION` in `safari.py` when changing its behavior.
- `src/safari_cli/policy.py`, `content.py`, `skill_cmd.py`: Screen Time/env guardrails, HTML/table/image helpers, bundled skill installer.

## Conventions

- `src/safari_cli/skills/safari/SKILL.md` is the bundled source of truth for the `safari` skill; `~/.agents/skills/safari/SKILL.md` is an installed copy (not stowed from `~/.dotfiles`).
- Use Conventional Commits (`feat`, `fix`, `perf`, `refactor`, `docs`, `chore`, `ci`); `release-please` (`release-please-config.json`) derives releases and version bumps from them. Mark `!` (`feat!:`, `fix!:`) for breaking contract changes (removing/renaming commands, flags, env vars, or JSON keys; changing JSON value types or exit-code semantics; dropping a supported Python minor version); keep additive changes (new commands, optional flags, extra JSON keys) without `!`.
- Run `just check` before committing (enforced by `.githooks/pre-commit`; enable with `just install-hooks`).
- Keep `uv.lock` in sync (`uv lock`) whenever changing `pyproject.toml`.

## Post-release local sync

After a `release-please` PR merges and the Release workflow finishes publishing:

```sh
git pull --ff-only origin main
uv tool install --force --refresh safari-cli && safari skill install --text && safari status --text
```
