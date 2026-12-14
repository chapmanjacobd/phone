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
c=$tmp/c
gx_test_init "$a"
gx_test_init "$b"
gx_test_init "$c"

gx_test_file "$a" foo.txt 'X\n'
gx_test_file "$a" dup.txt 'X\n'
gx_test_file "$a" other.txt 'Y\n'
gx_test_commit "$a" one

gx_test_file "$b" bar.txt 'Z\n'
gx_test_commit "$b" one

gx_test_file "$c" copy.txt 'X\n'
gx_test_commit "$c" one

oid=$(git -C "$a" rev-parse HEAD:foo.txt)

# The source is a target naming a file; only exact content matches count.
[ "$(git xwhere "$a@HEAD:foo.txt" "$b" "$c")" = "$c:copy.txt" ]
git xwhere "$a@HEAD:foo.txt" "$c" >/dev/null
! git xwhere "$a@HEAD:foo.txt" "$b" >/dev/null

# Every path with that content is reported, sorted.
[ "$(git xwhere --oid "$oid" "$a")" = "$a:dup.txt
$a:foo.txt" ]

# With no targets, the current repository is scanned.
[ "$(cd "$a" && git xwhere --oid "$oid" | head -1)" = '.:dup.txt' ]

# -z separates the label and the path with NUL.
[ "$(git xwhere -z --oid "$oid" "$c" | tr '\0' '\n')" = "$c
copy.txt" ]

# A directory or a missing path cannot be a source.
! git xwhere "$a@HEAD" "$b" 2>/dev/null
! git xwhere "$a@HEAD:nope" "$b" 2>/dev/null
! git xwhere --oid not-an-oid "$a" 2>/dev/null
