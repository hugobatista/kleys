## Internals

Documentation for project maintainers.

## Pre-release checklist

These steps are for maintainers only.

1. Confirm that `main` is clean and up to date with `origin/main`.

2. Bump the version in `pyproject.toml`, then update the lockfile:

   ```bash
   uv lock
   ```

3. Run the release checks:

   ```bash
   uv sync --frozen
   uv run --no-sync ruff check .
   uv run --no-sync ruff format --check .
   uv run --no-sync mypy
   uv run --no-sync pytest
   uv build
   ```

4. Commit the version bump and push to `main`.

5. Dispatch the draft release workflow:

   ```bash
   gh workflow run create_draft_release.yml --ref main
   ```

6. Review the draft release notes and publish the release manually when
   satisfied.

Publishing the GitHub release triggers the `pypi` workflow.
