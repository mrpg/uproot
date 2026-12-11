#!/usr/bin/env bash

set -euxo pipefail

# Sync dependencies
uv sync --extra dev --upgrade

# Build minified scripts
./minify.sh

# Run formatters and autofixes
uv run ruff check --fix src/uproot/
uv run black src/uproot/
uv run isort src/uproot/

# Run release checks
uv run pytest
./test-models.sh
uv run mypy
uv run bandit -r src/uproot/ -c pyproject.toml
uvx pip-audit
uv run deptry src/uproot/
uv run radon cc src/uproot/ -a -nb
uv run radon mi src/uproot/ -nb

# Commit and push changes
git add .
git commit -m "Release $1"
git push

# Add tag
git tag -a "$1" -m "Release $1"
git push --tags

# Build release artifacts reproducibly from a clean export of the tag, so that
# file modes and build leftovers in the working tree cannot leak into the wheel

SOURCE_DATE_EPOCH="$(git log -1 --format=%ct "$1")"

rm -rf ./dist/
export SOURCE_DATE_EPOCH
umask 022
src="$(mktemp -d)"
trap 'rm -rf "$src"' EXIT
git -c tar.umask=0022 archive "$1" | tar -x -C "$src"
uv build --wheel --out-dir "$PWD/dist/" "$src"

# Verify release artifacts
uv run twine check dist/uproot*.whl

# Finish
echo
echo OK
