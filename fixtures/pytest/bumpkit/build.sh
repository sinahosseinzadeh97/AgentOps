#!/usr/bin/env bash
# Builds the bumpkit fixture repository from history/ with fixed identities and dates,
# so every build yields the same commit ids. Each history/<step>/ holds tree/ (files
# copied over the worktree), commit.txt and optionally delete.txt. The same script as
# demo/ledgerly/build.sh, with this repository's own identity.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="${1:?usage: build.sh <output dir>}"
if [ -e "$out" ]; then
  echo "build.sh: refusing to overwrite $out" >&2
  exit 1
fi

# The host's git configuration (signing, templates, hooks) must not change commit ids.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME="Bumpkit Dev" GIT_AUTHOR_EMAIL="dev@bumpkit.example"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

git init -q -b main "$out"
for step in "$here"/history/*/; do
  cp -R "$step/tree/." "$out/"
  if [ -f "$step/delete.txt" ]; then
    (cd "$out" && xargs rm -f < "$step/delete.txt")
  fi
  # commit.txt: line 1 is the ISO-8601 date, the rest is the commit message.
  export GIT_AUTHOR_DATE="$(head -n 1 "$step/commit.txt")"
  export GIT_COMMITTER_DATE="$GIT_AUTHOR_DATE"
  git -C "$out" add -A
  tail -n +2 "$step/commit.txt" | git -C "$out" commit -q -F -
  echo "$(git -C "$out" rev-parse HEAD) $(basename "$step")"
done
