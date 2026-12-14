#!/bin/sh -eu
# 0BSD (BSD Zero Clause)
# shellcheck enable=

cd "$(dirname "$0")"
PATH=$PWD:$PATH
export PATH
. lib/git-x-test.sh

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

r=$tmp/r
gx_test_init "$r"
gx_test_file "$r" a.txt 'aa\n'
gx_test_file "$r" sub/b.txt 'bbb\n'
gx_test_commit "$r" one

tab=$(printf '\t')
oid=$(git -C "$r" rev-parse HEAD:a.txt)
size=$(git -C "$r" cat-file -s "$oid")

# The default is a recursive ls-tree of the target.
[ "$(git xls "$r" | head -1)" = "100644 blob $oid${tab}a.txt" ]
[ "$(git xls "$r" --name-only)" = 'a.txt
sub/b.txt' ]
[ "$(git xls "$r@HEAD" --name-only)" = 'a.txt
sub/b.txt' ]

# A directory target lists paths relative to itself.
[ "$(git xls "$r:sub" --name-only)" = 'b.txt' ]

# --long adds the blob size, like ls-tree -l.
[ "$(git xls --long "$r" | head -1 | tr -s ' ')" = "100644 blob $oid $size${tab}a.txt" ]

# -z keeps NUL separators for odd file names.
[ "$(git xls -z "$r" --name-only | tr '\0' '\n')" = 'a.txt
sub/b.txt' ]

# Bad targets are usage errors, not empty listings.
! git xls "$r@nope" 2>/dev/null
! git xls "$r:nope" 2>/dev/null
! git xls "$r:a.txt" 2>/dev/null
! git xls "$r" extra 2>/dev/null
