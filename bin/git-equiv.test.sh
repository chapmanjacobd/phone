#!/bin/sh -eu
# SPDX-License-Identifier: WTFPL
# shellcheck enable=

cd "$(dirname "$0")"
PATH=$PWD:$PATH
export PATH

repo=$(mktemp -d)
trap 'rm -rf "$repo"' EXIT

git -C "$repo" init -q
git -C "$repo" config user.email test@example.com
git -C "$repo" config user.name Test

# first has content "one"; second is an empty commit on top, so it shares
# first's tree without sharing its history. other has different content.
echo one > "$repo/f"
git -C "$repo" add f
git -C "$repo" commit -qm one
first=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" commit -q --allow-empty -m empty
second=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" tag v1 "$first"
main=$(git -C "$repo" symbolic-ref --short HEAD)

git -C "$repo" checkout -q -b other
echo two > "$repo/f"
git -C "$repo" commit -qam two
other=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" checkout -q "$main"

cd "$repo"

check_status () {
    want=$1
    shift
    got=0
    "$@" >/dev/null 2>&1 || got=$?
    if [ "$got" -ne "$want" ]; then
        echo "FAIL: '$*' exited $got, want $want" >&2
        exit 1
    fi
}

# Content equivalence is the default: different commits, same tree.
check_status 0 git equiv "$first" "$second"
check_status 0 git equiv v1 "$first"
check_status 1 git equiv "$first" "$other"
check_status 1 git equiv HEAD "$other"

# One ref compares with HEAD, which is the empty commit.
check_status 0 git equiv "$first"
check_status 1 git equiv "$other"

# --commit compares history instead, so the empty commit is not equivalent.
check_status 0 git equiv --commit HEAD "$second"
check_status 1 git equiv --commit HEAD "$first"

# --tree is the explicit form of the default.
check_status 0 git equiv --tree HEAD "$first"

check_status 2 git equiv
check_status 2 git equiv HEAD missing-ref
check_status 2 git equiv HEAD "$first" "$other"

# --quiet prints nothing on either outcome.
for refs in "$first" "$other"; do
    out=$(git equiv --quiet HEAD "$refs" 2>&1) || true
    if [ -n "$out" ]; then
        echo "FAIL: --quiet printed '$out'" >&2
        exit 1
    fi
done

# The human-readable result names the outcome.
out=$(git equiv HEAD "$first") || true
case $out in
    *'same content'*) ;;
    *) echo "FAIL: unexpected same-content output '$out'" >&2; exit 1 ;;
esac
out=$(git equiv HEAD "$other") || true
case $out in
    *'different content'*) ;;
    *) echo "FAIL: unexpected different-content output '$out'" >&2; exit 1 ;;
esac
out=$(git equiv --commit HEAD "$first") || true
case $out in
    *'different commits'*) ;;
    *) echo "FAIL: unexpected different-commit output '$out'" >&2; exit 1 ;;
esac

echo PASS
