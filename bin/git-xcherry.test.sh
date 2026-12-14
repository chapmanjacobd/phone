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

# The same change committed independently on both sides must count as present
# even though the commits have different hashes.
gx_test_file "$a" f.txt '1\n'
gx_test_commit "$a" base
gx_test_file "$a" f.txt '2\n'
gx_test_commit "$a" change
gx_test_file "$a" g.txt 'g\n'
gx_test_commit "$a" extra
git -C "$a" commit -q --allow-empty -m empty

gx_test_file "$b" f.txt '1\n'
gx_test_commit "$b" base
gx_test_file "$b" f.txt '3\n'
gx_test_commit "$b" b-change
gx_test_file "$b" h.txt 'h\n'
gx_test_commit "$b" b-only

a_extra=$(git -C "$a" rev-parse --short=7 HEAD~1)
a_change=$(git -C "$a" rev-parse --short=7 HEAD~2)
b_only=$(git -C "$b" rev-parse --short=7 HEAD)
b_change=$(git -C "$b" rev-parse --short=7 HEAD~1)

[ "$(git xcherry "$a" "$b" || true)" = "$a: $a_extra extra
$a: $a_change change" ]

[ "$(git xcherry --reverse "$a" "$b" || true)" = "$b: $b_only b-only
$b: $b_change b-change" ]

[ "$(git xcherry --both "$a" "$b" || true)" = "$a: $a_extra extra
$a: $a_change change
$b: $b_only b-only
$b: $b_change b-change" ]

# Identical histories have nothing missing, and the status says so.
[ -z "$(git xcherry "$a" "$a")" ]
git xcherry "$a" "$a"
! git xcherry -q "$a" "$b"

# A path target would scope the patches, which would make ids incomparable.
! git xcherry "$a:sub" "$b" 2>/dev/null
