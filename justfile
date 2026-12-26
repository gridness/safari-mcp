set shell := ["zsh", "-cu"]

default:
    @just --list

# Sync dependencies with uv
sync:
    uv sync

# Run the Safari CLI
run *args:
    uv run safari {{args}}

# Run unit tests
test *args:
    uv run pytest {{args}}

# Run ruff lint checks
lint:
    uv run ruff check .

# Format code with ruff
fmt:
    uv run ruff format .

# Run lint and tests
check: lint test

# Build sdist and wheel
build:
    uv build
