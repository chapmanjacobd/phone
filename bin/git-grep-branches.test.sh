#!/bin/sh -eu
# shellcheck enable=

cd "$(dirname "$0")"
PATH=$PWD:$PATH
export PATH

repo=$(mktemp -d)
trap 'rm -rf "$repo"' EXIT

git -C "$repo" init -q --initial-branch=main
git -C "$repo" config user.email test@example.com
git -C "$repo" config user.name Test

printf 'needle\n' >"$repo/file"
git -C "$repo" add file
git -C "$repo" commit -qm initial
initial=$(git -C "$repo" rev-parse HEAD)

printf 'other\n' >"$repo/file"
git -C "$repo" commit -qam remove
git -C "$repo" branch feature "$initial"
git -C "$repo" update-ref refs/remotes/origin/remote-only "$initial"
git -C "$repo" tag v1 "$initial"

tip_output=$(git -C "$repo" grep-branches needle)
case $tip_output in
    *'refs/heads/feature:file:needle'*'refs/remotes/origin/remote-only:file:needle'*) ;;
    *) printf 'unexpected tip output:\n%s\n' "$tip_output" >&2; exit 1 ;;
esac

count_output=$(git -C "$repo" grep-branches --count needle)
case $count_output in
    *'refs/heads/feature 1'*'refs/remotes/origin/remote-only 1'*) ;;
    *) printf 'unexpected count output:\n%s\n' "$count_output" >&2; exit 1 ;;
esac

case $count_output in
    *refs/tags/v1*) printf 'default search unexpectedly included a tag:\n%s\n' "$count_output" >&2; exit 1 ;;
esac

local_count_output=$(git -C "$repo" grep-branches --local --count needle)
case $local_count_output in
    'refs/heads/feature 1') ;;
    *) printf 'unexpected local-only count output:\n%s\n' "$local_count_output" >&2; exit 1 ;;
esac

remote_count_output=$(git -C "$repo" grep-branches --remote --count needle)
case $remote_count_output in
    'refs/remotes/origin/remote-only 1') ;;
    *) printf 'unexpected remote-only count output:\n%s\n' "$remote_count_output" >&2; exit 1 ;;
esac

tags_count_output=$(git -C "$repo" grep-branches --tags --count needle)
case $tags_count_output in
    *'refs/tags/v1 1'*) ;;
    *) printf 'tag search omitted the matching tag:\n%s\n' "$tags_count_output" >&2; exit 1 ;;
esac

history_output=$(git -C "$repo" grep-branches --history needle)
case $history_output in
    *"refs/heads/main $initial:file:needle"*) ;;
    *) printf 'history output omitted the reachable matching commit:\n%s\n' "$history_output" >&2; exit 1 ;;
esac

history_count_output=$(git -C "$repo" grep-branches --history --count needle)
case $history_count_output in
    *'refs/heads/main 1'*) ;;
    *) printf 'history count omitted the reachable matching commit:\n%s\n' "$history_count_output" >&2; exit 1 ;;
esac

echo PASS
