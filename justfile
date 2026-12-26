set shell := ["zsh", "-cu"]

default:
    @just --list

# Sync dependencies with uv
sync:
    uv sync --dev

# Run the Safari CLI
run *args:
    uv run safari {{args}}

# Check JavaScript syntax with Node
check-js:
    node --check src/safari_cli/bridge.js
    node --check src/safari_cli/dom.js
    node --check tests/bridge_harness.js
    node --check tests/dom_harness.js

# Run ruff lint and format checks
lint:
    uv run ruff check .
    uv run ruff format --check .

# Run static type checks with ty
typecheck:
    uv run ty check

# Format code with ruff
fmt:
    uv run ruff format .

# Run unit tests
test *args:
    uv run pytest {{args}}

# Check lockfile sync with pyproject.toml
check-lock:
    uv lock --check

# Run all checks (JS syntax, lockfile, lint, format, typecheck, tests)
check: check-js check-lock lint typecheck test

# Build sdist and wheel
build:
    uv build

# Enable repository git hooks
install-hooks:
    git config core.hooksPath .githooks
