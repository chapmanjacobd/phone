#!/bin/sh
# Fixtures shared by the git-x*.test.sh suites. Sourced, never executed.

# gx_test_init <dir> [<initial-branch>]
gx_test_init() {
    mkdir -p "$1"
    git init -q ${2:+-b "$2"} "$1"
    git -C "$1" config user.email test@example.com
    git -C "$1" config user.name Test
    git -C "$1" config commit.gpgsign false
}

# gx_test_commit <dir> <message>
gx_test_commit() {
    git -C "$1" add -A
    git -C "$1" commit -qm "$2"
}

# gx_test_file <dir> <path> <content>  (creates parent directories, %b escapes)
gx_test_file() {
    mkdir -p "$1/$(dirname "$2")"
    printf '%b' "$3" > "$1/$2"
}
