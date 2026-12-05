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

6. Run the advisory unkernel end-to-end test against the release branch:

   ```bash
   gh workflow run unkernel-e2e.yml \
     --ref "release/vX.Y.Z"
   ```

   The draft workflow triggers the same test automatically. It resolves
   `latest` to a concrete unkernel version and records it in the job summary.
   To pin a specific version, use
   `gh workflow run unkernel-e2e.yml -f unkernel_version=<version>`.

   The result is **advisory**: a failure does not block publishing. Review it
   and decide whether the failure is an accepted unkernel limitation.

7. Review the draft release notes and publish the release manually when
   satisfied.

Publishing the GitHub release triggers the `pypi` workflow. The `pypi` job
does not depend on `unkernel-e2e` and publishes even if the advisory test
failed.
