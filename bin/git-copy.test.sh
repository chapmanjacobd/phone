#!/bin/sh -eu
# SPDX-License-Identifier: WTFPL
# shellcheck enable=

cd "$(dirname "$0")"
PATH=$PWD:$PATH
export PATH

root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT

src=$root/src
git -C "$root" init -q "$src"
git -C "$src" config user.email test@example.com
git -C "$src" config user.name Test

new_dst () {
    name=$1
    git -C "$root" init -q "$root/$name"
    git -C "$root/$name" config user.email test@example.com
    git -C "$root/$name" config user.name Test
    echo base >"$root/$name/base"
    git -C "$root/$name" add base
    git -C "$root/$name" commit -qm base
}

fail () {
    echo "FAIL: $*" >&2
    exit 1
}

check_status () {
    want=$1
    shift
    got=0
    "$@" >/dev/null 2>&1 || got=$?
    [ "$got" -eq "$want" ] || fail "'$*' exited $got, want $want"
}

subjects () {
    git -C "$1" log --reverse --format=%s
}

# src: a file add and rename, a commit mixing two directories, three ordinary
# commits, and an empty one. Alice authors the middle ordinary commit so a
# copy can be checked against her.
echo old >"$src/old.txt"
git -C "$src" add old.txt
git -C "$src" commit -qm 'add old'
old_add=$(git -C "$src" rev-parse HEAD)

git -C "$src" mv old.txt new.txt
git -C "$src" commit -qm 'rename old'
renamed=$(git -C "$src" rev-parse HEAD)

mkdir -p "$src/bin" "$src/notes"
echo tool >"$src/bin/tool"
echo skip >"$src/notes/skip"
git -C "$src" add bin notes
git -C "$src" commit -qm 'add tool and notes'
mixed=$(git -C "$src" rev-parse HEAD)

echo one >"$src/one"
git -C "$src" add one
git -C "$src" commit -qm 'add one'
c1=$(git -C "$src" rev-parse HEAD)

echo two >"$src/two"
git -C "$src" add two
GIT_AUTHOR_NAME=Alice GIT_AUTHOR_EMAIL=alice@example.com \
    git -C "$src" commit -qm 'add two'
c2=$(git -C "$src" rev-parse HEAD)

echo three >"$src/three"
git -C "$src" add three
git -C "$src" commit -qm 'add three'
c3=$(git -C "$src" rev-parse HEAD)

git -C "$src" commit -q --allow-empty -m 'empty commit'
c4=$(git -C "$src" rev-parse HEAD)

cd "$src"

# The last three commits include the empty one, which is dropped.
new_dst last-three
check_status 0 git copy -3 "$root/last-three"
want='base
add two
add three'
[ "$(subjects "$root/last-three")" = "$want" ] ||
    fail "last-three subjects: $(subjects "$root/last-three")"
[ -e "$root/last-three/two" ] || fail 'last-three did not copy two'
[ "$(git -C "$root/last-three" log -1 --format='%an')" = Test ] ||
    fail 'last-three did not keep the author'
[ "$(git -C "$root/last-three" log --format='%an' --grep='add two' -1)" = Alice ] ||
    fail 'last-three did not keep the author of add two'

# Several commits are applied in the order given, not in history order.
new_dst two-revs
check_status 0 git copy "$c3" "$c1" "$root/two-revs"
want='base
add three
add one'
[ "$(subjects "$root/two-revs")" = "$want" ] ||
    fail "two-revs subjects: $(subjects "$root/two-revs")"

# A range copies the commits after its left side.
new_dst range
check_status 0 git copy "$c1..$c3" "$root/range"
want='base
add two
add three'
[ "$(subjects "$root/range")" = "$want" ] ||
    fail "range subjects: $(subjects "$root/range")"

# A pathspec limits the copy to matching changes in the commit.
new_dst paths
check_status 0 git copy "$mixed" "$root/paths" -- bin
[ -e "$root/paths/bin/tool" ] || fail 'paths did not copy bin/tool'
[ -e "$root/paths/notes/skip" ] && fail 'paths copied notes/skip'
want='base
add tool and notes'
[ "$(subjects "$root/paths")" = "$want" ] ||
    fail "paths subjects: $(subjects "$root/paths")"

# A pathspec that matches nothing copies nothing.
new_dst no-paths
head_before=$(git -C "$root/no-paths" rev-parse HEAD)
check_status 1 git copy "$mixed" "$root/no-paths" -- missing
[ "$(git -C "$root/no-paths" rev-parse HEAD)" = "$head_before" ] ||
    fail 'no-paths changed the destination'

# A pathspec must not reach back to an ancestor that touches the path.
new_dst no-ancestor
head_before=$(git -C "$root/no-ancestor" rev-parse HEAD)
check_status 1 git copy "$c1" "$root/no-ancestor" -- bin
[ "$(git -C "$root/no-ancestor" rev-parse HEAD)" = "$head_before" ] ||
    fail 'no-ancestor copied an ancestor that touches bin'

# A dry run lists the commits and leaves the destination alone.
new_dst dry-run
head_before=$(git -C "$root/dry-run" rev-parse HEAD)
out=$(git copy -n "$c2" "$root/dry-run")
[ "$(git -C "$root/dry-run" rev-parse HEAD)" = "$head_before" ] ||
    fail 'dry-run changed the destination'
case $out in
    *'add two'*) ;;
    *) fail "dry-run output: $out" ;;
esac

# The verbose preview lists the files each commit changes.
new_dst preview
out=$(git copy -n -v "$mixed" "$root/preview")
case $out in
    *'A bin/tool'*) ;;
    *) fail "verbose preview lacks per-commit path: $out" ;;
esac
case $out in
    *'notes/skip'*) ;;
    *) fail "verbose preview lacks second path: $out" ;;
esac

# Every preview ends with the full, deduplicated file list.
out=$(git copy -n "$mixed" "$root/preview")
case $out in
    *'Files (2):'*'bin/tool'*'notes/skip'*) ;;
    *) fail "preview file list: $out" ;;
esac

# The pathspec applies to the preview too.
out=$(git copy -n -v "$mixed" "$root/preview" -- bin)
case $out in
    *'A bin/tool'*) ;;
    *) fail "filtered preview lacks bin/tool: $out" ;;
esac
case $out in
    *'notes/skip'*) fail "filtered preview mentions an excluded path: $out" ;;
esac

# The preview names a commit that supplies a path the copy needs.
new_dst dependency
renamed_short=$(git -C "$src" show -s --format=%h "$renamed")
old_add_short=$(git -C "$src" show -s --format=%h "$old_add")
out=$(git copy -n "$renamed" "$root/dependency")
case $out in
    *'Missing from destination:'*) ;;
    *) fail "dependency preview lacks the missing section: $out" ;;
esac
case $out in
    *"old.txt needed by $renamed_short"*) ;;
    *) fail "dependency preview lacks old.txt: $out" ;;
esac
case $out in
    *"$old_add_short (add old), which is not in the copy"*) ;;
    *) fail "dependency preview lacks the provider: $out" ;;
esac

# Copying an already-applied commit is a no-op, not an error.
check_status 0 git copy "$c2" "$root/dry-run"
head_before=$(git -C "$root/dry-run" rev-parse HEAD)
check_status 0 git copy "$c2" "$root/dry-run"
[ "$(git -C "$root/dry-run" rev-parse HEAD)" = "$head_before" ] ||
    fail 're-copy added a commit'

# --keep-empty keeps a commit that adds nothing.
new_dst keep-empty
check_status 0 git copy --keep-empty "$c4" "$root/keep-empty"
want='base
empty commit'
[ "$(subjects "$root/keep-empty")" = "$want" ] ||
    fail "keep-empty subjects: $(subjects "$root/keep-empty")"

# Usage errors.
check_status 2 git copy "$root/dry-run"
check_status 2 git copy -1 "$root"
check_status 2 git copy -1 "$root/does-not-exist"
check_status 2 git copy --bogus -1 "$root/dry-run"
check_status 2 git copy -0 "$root/dry-run"

echo PASS
