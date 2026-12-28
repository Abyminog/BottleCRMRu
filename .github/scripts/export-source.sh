#!/usr/bin/env bash
# Run from the workflow checkout. Never execute a build from a foreign SHA.
set -euo pipefail
reject() {
  echo "::error::$1" >&2
  exit 1
}
[[ "$SOURCE_SHA" =~ ^[0-9a-f]{40}$ ]] || reject "A full lowercase commit SHA is required."
[[ "$BRANCH" == l10n-ru || "$BRANCH" == extensions ]] || reject "Unsupported source branch."
[[ "$(git cat-file -t "$SOURCE_SHA")" == commit ]] || reject "Unknown source commit."
git merge-base --is-ancestor "$SOURCE_SHA" "refs/remotes/origin/$BRANCH" ||
  reject "The commit does not belong to the selected source branch."
mkdir "$RUNNER_TEMP/source"
git archive "$SOURCE_SHA" | tar -x -C "$RUNNER_TEMP/source"
printf 'Workflow ref: %s\nSource: %s at %s\n' "$GITHUB_REF" "$BRANCH" "$SOURCE_SHA" >> "$GITHUB_STEP_SUMMARY"
