#!/bin/sh -eu
# 0BSD (BSD Zero Clause)
# shellcheck enable=

cd "$(dirname "$0")"
PATH=$PWD:$PATH
export PATH
. lib/git-x-test.sh

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

a=$tmp/a
b=$tmp/b
gx_test_init "$a"
gx_test_init "$b"

# a and b share two files, differ in every other way xnames reports.
gx_test_file "$a" same.txt 'same\n'
gx_test_file "$a" mod.txt 'old\n'
gx_test_file "$a" del.txt 'gone\n'
gx_test_file "$a" mode.txt 'm\n'
gx_test_file "$a" moved.txt 'unique-move\n'
gx_test_file "$a" sub/keep.txt 'k\n'
gx_test_file "$a" sub/only-a.txt 'a\n'
gx_test_commit "$a" one

gx_test_file "$b" same.txt 'same\n'
gx_test_file "$b" mod.txt 'new\n'
gx_test_file "$b" add.txt 'new-file\n'
gx_test_file "$b" mode.txt 'm\n'
chmod 755 "$b/mode.txt"
gx_test_file "$b" moved-away.txt 'unique-move\n'
gx_test_file "$b" sub/keep.txt 'k\n'
gx_test_file "$b" sub/only-b.txt 'b\n'
gx_test_commit "$b" one

# Default ref is HEAD, and the repo may be named by path alone.
expected='A add.txt
D del.txt
M mod.txt
T mode.txt
A moved-away.txt
D moved.txt
D sub/only-a.txt
A sub/only-b.txt'
actual=$(git xnames "$a" "$b") || true
[ "$actual" = "$expected" ] || {
    printf 'default output:\n%s\n' "$actual" >&2
    exit 1
}

# Exit 0 when the trees match, 1 when they do not, 2 on a bad target.
git xnames "$a" "$a" >/dev/null
! git xnames "$a" "$b" >/dev/null
! git xnames "$a" "$tmp/nope" 2>/dev/null

# --quiet prints nothing and still reports the difference in the status.
[ -z "$(git xnames -q "$a" "$b")" ]
git xnames -q "$a" "$a"

# --moved pairs identical content by object id and drops the A/D pair.
expected='A add.txt
D del.txt
M mod.txt
T mode.txt
R moved.txt -> moved-away.txt
D sub/only-a.txt
A sub/only-b.txt'
actual=$(git xnames --moved "$a" "$b") || true
[ "$actual" = "$expected" ] || {
    printf -- '--moved output:\n%s\n' "$actual" >&2
    exit 1
}

# --moved with no matching content still reports plain adds and deletes.
[ "$(git xnames --moved "$a" "$b" -- 'mod.txt' 'del.txt' 'add.txt' || true)" = 'A add.txt
D del.txt
M mod.txt' ]

# A path inside the target is compared relative to itself, which is how a
# vendored directory is compared against another repository's root.
expected='D only-a.txt
A only-b.txt'
actual=$(git xnames "$a@HEAD:sub" "$b:sub") || true
[ "$actual" = "$expected" ] || {
    printf 'subtree output:\n%s\n' "$actual" >&2
    exit 1
}

# Pathspecs match the whole relative path; * crosses directory separators.
expected='M mod.txt
A moved-away.txt
D moved.txt
D sub/only-a.txt
A sub/only-b.txt'
actual=$(git xnames "$a" "$b" -- 'mod.txt' 'moved*' 'sub/*') || true
[ "$actual" = "$expected" ] || {
    printf 'pathspec output:\n%s\n' "$actual" >&2
    exit 1
}

# --status filters the listing but not the exit status.
[ "$(git xnames --status=MT "$a" "$b")" = 'M mod.txt
T mode.txt' ]
! git xnames -q --status=MT "$a" "$b"

# --stat summarizes; --json is the machine form.
[ "$(git xnames --stat "$a" "$b")" = 'added 3, deleted 3, modified 1, mode 1, moved 0, same 2' ]
[ "$(git xnames --stat --moved "$a" "$b")" = 'added 2, deleted 2, modified 1, mode 1, moved 1, same 2' ]
[ "$(git xnames --json "$a" "$b")" = '{"added":3,"deleted":3,"modified":1,"mode":1,"moved":0,"same":2,"identical":false}' ]

# --same includes identical paths, marked with =.
expected='= same.txt
= sub/keep.txt'
actual=$(git xnames --same --status='=' "$a" "$b") || true
[ "$actual" = "$expected" ] || {
    printf -- '--same output:\n%s\n' "$actual" >&2
    exit 1
}

# -z separates fields with NUL so newlines in names stay parseable.
[ "$(git xnames -z "$a" "$b" | tr '\0' '\n')" = 'A
add.txt
D
del.txt
M
mod.txt
T
mode.txt
A
moved-away.txt
D
moved.txt
D
sub/only-a.txt
A
sub/only-b.txt' ]

# Mode-only changes are invisible to plain content comparison.
printf 'mode\n' > "$a/mode-only.txt"
chmod 644 "$a/mode-only.txt"
printf 'mode\n' > "$b/mode-only.txt"
chmod 755 "$b/mode-only.txt"
gx_test_commit "$a" mode
gx_test_commit "$b" mode
[ "$(git xnames --status=T "$a" "$b" | grep mode-only)" = 'T mode-only.txt' ]

# An unknown path in a target is a usage error, not an empty comparison.
! git xnames "$a@HEAD:nope" "$b" 2>/dev/null

# Repositories are not modified by reading them.
[ -z "$(git -C "$a" status --porcelain)" ]
[ -z "$(git -C "$b" status --porcelain)" ]
