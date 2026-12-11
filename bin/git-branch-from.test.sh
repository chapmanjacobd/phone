#!/bin/sh -eu
# 0BSD (BSD Zero Clause)
# shellcheck enable=
#
# Network tests use octocat/Hello-World, a tiny public repository whose default
# branch is master, so the real fetches stay fast and stable.

cd "$(dirname "$0")"
PATH=$PWD:$PATH
export PATH

repo=$(mktemp -d)
outside=$(mktemp -d)
trap 'rm -rf "$repo" "$outside"' EXIT

git -C "$repo" init -q --initial-branch=trunk

fail () {
    echo "FAIL: $*" >&2
    exit 1
}

run_status () {
    set +e
    "$@" >/dev/null 2>&1
    s=$?
    set -e
    echo "$s"
}

check () {
    want=$1
    shift
    got=$("$@") || fail "'$*' failed"
    if [ "$got" != "$want" ]; then
        printf 'FAIL: %s\ngot:\n%s\nwant:\n%s\n' "$*" "$got" "$want" >&2
        exit 1
    fi
}

check_status () {
    want=$1
    shift
    got=$(run_status "$@")
    if [ "$got" != "$want" ]; then
        fail "'$*' exited $got, want $want"
    fi
}

# A URL is required.
check_status 2 git branch-from

# It has to run somewhere git can write.
check_status 1 sh -c "cd '$outside' && git branch-from octocat/Hello-World:master"

cd "$repo"

# The URL itself has to name a branch.
check_status 2 git branch-from octocat/Hello-World

# An unknown branch is an error, not an empty local branch.
check_status 1 git branch-from octocat/Hello-World:no-such-branch --no-checkout

# The local branch is created, and --no-checkout leaves the checkout alone.
git branch-from https://github.com/octocat/Hello-World/commits/master --no-checkout --branch hello >/dev/null 2>&1
check hello git branch --format '%(refname:short)'
check trunk git symbolic-ref --short HEAD

# A /tree/ URL carries a path after the branch name.
git branch-from https://github.com/octocat/Hello-World/tree/master/README.md --no-checkout >/dev/null 2>&1
check "$(git ls-remote https://github.com/octocat/Hello-World refs/heads/master | cut -f1)" git rev-parse refs/heads/master

# Without --no-checkout the branch is checked out.
git branch-from octocat/Hello-World:master --branch hello >/dev/null 2>&1
check hello git symbolic-ref --short HEAD

# Local commits that the remote branch does not have block the update.
git -c user.name=test -c user.email=test@example.com commit -q --allow-empty --message "local only"
check_status 1 git branch-from octocat/Hello-World:master --branch hello

# --reset discards them and mirrors the remote tip.
git branch-from octocat/Hello-World:master --branch hello --reset >/dev/null 2>&1
check "$(git ls-remote https://github.com/octocat/Hello-World refs/heads/master | cut -f1)" git rev-parse refs/heads/hello

echo PASS
