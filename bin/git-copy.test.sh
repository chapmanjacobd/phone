#!/bin/sh -eu
# 0BSD (BSD Zero Clause)
# shellcheck enable=

cd "$(dirname "$0")"
PATH=$PWD:$PATH
export PATH

ask_all='--add=ask --rename=ask --modify=ask'
existing_all='--add=skip --rename=skip --modify=existing'
move_existing='--add=skip --rename=existing --modify=existing'
move_all='--add=skip --rename=include --modify=existing'

root=$(mktemp -d)
tilde_dst=
trap 'rm -rf "$root" "$tilde_dst"' EXIT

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

new_dst_file () {
    name=$1 file=$2 content=$3
    new_dst "$name"
    printf '%s\n' "$content" >"$root/$name/$file"
    git -C "$root/$name" add "$file"
    git -C "$root/$name" commit -qm "add $file"
}

new_home_dst () {
    tilde_dst=$(mktemp -d "$HOME/.git-copy-test.XXXXXX")
    git -C "$tilde_dst" init -q
    git -C "$tilde_dst" config user.email test@example.com
    git -C "$tilde_dst" config user.name Test
    echo base >"$tilde_dst/base"
    git -C "$tilde_dst" add base
    git -C "$tilde_dst" commit -qm base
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

# A commit that changes one file the destination has and adds one it does not,
# a commit that only adds a file, a deletion, and a rename.
echo before >"$src/existing"
git -C "$src" add existing
git -C "$src" commit -qm 'add existing'

echo after >"$src/existing"
echo surprise >"$src/brand-new"
git -C "$src" add existing brand-new
git -C "$src" commit -qm 'update existing and add brand-new'
existing_update=$(git -C "$src" rev-parse HEAD)

echo only >"$src/only-new"
git -C "$src" add only-new
git -C "$src" commit -qm 'add only new'
only_new=$(git -C "$src" rev-parse HEAD)

echo doomed >"$src/doomed"
git -C "$src" add doomed
git -C "$src" commit -qm 'add doomed'
git -C "$src" rm -q doomed
git -C "$src" commit -qm 'remove doomed'
doomed_remove=$(git -C "$src" rev-parse HEAD)

git -C "$src" mv existing renamed-existing
git -C "$src" commit -qm 'rename existing'
existing_rename=$(git -C "$src" rev-parse HEAD)

# A file the destination has with different content, and a commit that changes
# a line whose context covers that difference: applying verbatim fails, but a
# 3-way merge against the destination can combine the two.
printf 'one\ntwo\nthree\nfour\nfive\nsix\nseven\n' >"$src/merge-me"
git -C "$src" add merge-me
git -C "$src" commit -qm 'add merge-me'
printf 'ONE\ntwo\nthree\nfour\nfive\nsix\nseven\n' >"$src/merge-me"
git -C "$src" commit -qam 'capitalize the first line'
merge_commit=$(git -C "$src" rev-parse HEAD)

# A commit that conflicts with the destination, followed by one that does not.
printf 'one\ntwo\nthree\n' >"$src/clash"
git -C "$src" add clash
git -C "$src" commit -qm 'add clash'
printf 'one\nTWO\nthree\n' >"$src/clash"
git -C "$src" commit -qam 'change the middle line'
clash_commit=$(git -C "$src" rev-parse HEAD)
printf 'old\n' >"$src/other"
git -C "$src" add other
git -C "$src" commit -qm 'add other'
printf 'new\n' >"$src/other"
git -C "$src" commit -qam 'update other'
other_update=$(git -C "$src" rev-parse HEAD)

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

# The documented ~/destination form is accepted.
new_home_dst
tilde_path=${tilde_dst#"$HOME"/}
if ! out=$(git copy "$c1" "~/$tilde_path" 2>&1); then
    fail "tilde destination failed: $out"
fi
want='base
add one'
[ "$(subjects "$tilde_dst")" = "$want" ] ||
    fail "tilde destination subjects: $(subjects "$tilde_dst")"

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

# Paths that git quotes in --name-status, such as non-ASCII names and names
# with a tab, are still copied. A quoted name used as a pathspec matches
# nothing, which used to drop the whole commit.
accented=$(printf 'caf\303\251.txt')
tabbed=$(printf 'tab\tname.txt')
printf 'accented\n' >"$src/$accented"
printf 'tabbed\n' >"$src/$tabbed"
git -C "$src" add "$accented" "$tabbed"
git -C "$src" commit -qm 'add quoted names'
quoted_names=$(git -C "$src" rev-parse HEAD)
new_dst quoted-names
check_status 0 git copy "$quoted_names" "$root/quoted-names"
[ "$(cat "$root/quoted-names/$accented")" = accented ] ||
    fail 'quoted-names did not copy the non-ASCII path'
[ "$(cat "$root/quoted-names/$tabbed")" = tabbed ] ||
    fail 'quoted-names did not copy the path with a tab'
want='base
add quoted names'
[ "$(subjects "$root/quoted-names")" = "$want" ] ||
    fail "quoted-names subjects: $(subjects "$root/quoted-names")"

# A copy started from a subdirectory still works, because git prints
# root-relative paths but reads pathspecs relative to the working directory.
new_dst subdir
if ! out=$(cd "$src/bin" && git copy "$mixed" ../../subdir 2>&1); then
    fail "subdir copy failed: $out"
fi
[ "$(cat "$root/subdir/bin/tool")" = tool ] ||
    fail 'subdir did not copy bin/tool'
[ "$(cat "$root/subdir/notes/skip")" = skip ] ||
    fail 'subdir did not copy notes/skip'
want='base
add tool and notes'
[ "$(subjects "$root/subdir")" = "$want" ] ||
    fail "subdir subjects: $(subjects "$root/subdir")"

# Pathspecs keep their meaning when copying from a nested source directory.
mkdir -p "$src/pathspec/sub" "$src/pathspec/other"
echo sub >"$src/pathspec/sub/file"
echo other >"$src/pathspec/other/file"
git -C "$src" add pathspec
git -C "$src" commit -qm 'add pathspec files'
pathspec_commit=$(git -C "$src" rev-parse HEAD)
new_dst nested-pathspec
if ! out=$(cd "$src/pathspec/sub" && \
    git copy "$pathspec_commit" "$root/nested-pathspec" -- . 2>&1); then
    fail "nested-pathspec failed: $out"
fi
[ -e "$root/nested-pathspec/pathspec/sub/file" ] ||
    fail 'nested-pathspec did not copy the selected path'
[ ! -e "$root/nested-pathspec/pathspec/other/file" ] ||
    fail 'nested-pathspec copied a path outside the selected directory'

# A dry run must preserve progress for an interrupted copy.
new_dst dry-run-state
progress_dir=$(git -C "$root/dry-run-state" rev-parse --absolute-git-dir)/git-copy
mkdir -p "$progress_dir"
printf 'sentinel\n' >"$progress_dir/state.sqlite"
check_status 1 git copy -n "$mixed" "$root/dry-run-state" -- missing
[ -f "$progress_dir/state.sqlite" ] ||
    fail 'dry-run deleted resumable progress'

# Skipping every kind applies changes to files the destination already has and
# ignores the paths a commit adds.
new_dst_file existing-only existing before
check_status 0 git copy $existing_all "$existing_update" "$root/existing-only"
[ "$(cat "$root/existing-only/existing")" = after ] ||
    fail 'existing-only did not update existing'
[ -e "$root/existing-only/brand-new" ] &&
    fail 'existing-only copied an added file'
want='base
add existing
update existing and add brand-new'
[ "$(subjects "$root/existing-only")" = "$want" ] ||
    fail "existing-only subjects: $(subjects "$root/existing-only")"

# A commit that only adds files is dropped, and the destination stays put.
new_dst existing-only-add
head_before=$(git -C "$root/existing-only-add" rev-parse HEAD)
check_status 1 git copy $existing_all "$only_new" "$root/existing-only-add"
[ "$(git -C "$root/existing-only-add" rev-parse HEAD)" = "$head_before" ] ||
    fail 'existing-only changed the destination for an added file'

# A deletion still applies when the destination has the file.
new_dst_file existing-only-delete doomed doomed
check_status 0 git copy $existing_all "$doomed_remove" "$root/existing-only-delete"
[ -e "$root/existing-only-delete/doomed" ] &&
    fail 'existing-only kept a deleted file'
want='base
add doomed
remove doomed'
[ "$(subjects "$root/existing-only-delete")" = "$want" ] ||
    fail "existing-only delete subjects: $(subjects "$root/existing-only-delete")"

# A rename would add a path, so neither side is copied.
new_dst_file existing-only-rename existing after
check_status 1 git copy $existing_all "$existing_rename" "$root/existing-only-rename"
[ "$(cat "$root/existing-only-rename/existing")" = after ] ||
    fail 'existing-only renamed the old path'
[ -e "$root/existing-only-rename/renamed-existing" ] &&
    fail 'existing-only created the rename target'

# --rename=existing keeps that strictness for additions while moving files the
# destination has. A rename whose source is missing stays out.
new_dst_file policy-rename-existing existing after
if ! out=$(git copy $move_existing \
    "$renamed" "$existing_rename" "$root/policy-rename-existing" 2>&1); then
    fail "policy-rename-existing failed: $out"
fi
[ -e "$root/policy-rename-existing/existing" ] &&
    fail 'policy-rename-existing kept the rename source'
[ "$(cat "$root/policy-rename-existing/renamed-existing")" = after ] ||
    fail 'policy-rename-existing did not move the existing file'
[ -e "$root/policy-rename-existing/new.txt" ] &&
    fail 'policy-rename-existing copied a rename whose source it lacks'

# --rename=include overrides the skipped kinds for renames, and the source the
# rename needs is still added without an --add override.
new_dst policy-rename-include
old_add_short=$(git -C "$src" show -s --format=%h "$old_add")
if ! out=$(git copy $move_all "$renamed" \
    "$root/policy-rename-include" 2>&1); then
    fail "policy-rename-include failed: $out"
fi
want="base
git copy: add old.txt as of $old_add_short
rename old"
[ "$(subjects "$root/policy-rename-include")" = "$want" ] ||
    fail "policy-rename-include subjects: $(subjects "$root/policy-rename-include")"
[ -e "$root/policy-rename-include/old.txt" ] &&
    fail 'policy-rename-include kept the rename source'
[ "$(cat "$root/policy-rename-include/new.txt")" = old ] ||
    fail 'policy-rename-include did not move the file'

# --add=skip leaves out a new file while still copying the rest of the commit.
new_dst_file policy-add-skip existing before
if ! out=$(git copy --add=skip "$existing_update" \
    "$root/policy-add-skip" 2>&1); then
    fail "policy-add-skip failed: $out"
fi
[ "$(cat "$root/policy-add-skip/existing")" = after ] ||
    fail 'policy-add-skip did not modify the existing file'
[ -e "$root/policy-add-skip/brand-new" ] &&
    fail 'policy-add-skip copied the added file'

# --delete=skip leaves deletions out.
new_dst_file policy-delete-skip doomed doomed
head_before=$(git -C "$root/policy-delete-skip" rev-parse HEAD)
check_status 1 git copy --delete=skip "$doomed_remove" "$root/policy-delete-skip"
[ -e "$root/policy-delete-skip/doomed" ] ||
    fail 'delete=skip removed the file'
[ "$(git -C "$root/policy-delete-skip" rev-parse HEAD)" = "$head_before" ] ||
    fail 'delete=skip changed the destination'

# --modify=skip leaves a modification out and still copies the addition.
new_dst_file policy-modify-skip existing before
check_status 0 git copy --modify=skip "$existing_update" "$root/policy-modify-skip"
[ "$(cat "$root/policy-modify-skip/existing")" = before ] ||
    fail 'modify=skip modified the existing file'
[ -e "$root/policy-modify-skip/brand-new" ] ||
    fail 'modify=skip dropped the added file'

# Skipping every other kind leaves only renames.
new_dst_file policy-rename-only existing after
check_status 0 git copy --add=skip --modify=skip --delete=skip \
    "$existing_rename" "$root/policy-rename-only"
[ -e "$root/policy-rename-only/existing" ] &&
    fail 'rename-only kept the old path'
[ "$(cat "$root/policy-rename-only/renamed-existing")" = after ] ||
    fail 'rename-only did not create the rename target'

# Without the option the same commit adds the new file.
new_dst_file existing-only-off existing before
check_status 0 git copy "$existing_update" "$root/existing-only-off"
[ -e "$root/existing-only-off/brand-new" ] ||
    fail 'default copy did not add the new file'

# The preview shows only the changes skipping every kind would copy.
new_dst_file existing-only-preview existing before
out=$(git copy -n -v $existing_all "$existing_update" "$root/existing-only-preview")
case $out in
    *'M existing'*) ;;
    *) fail "existing-only preview lacks existing: $out" ;;
esac
case $out in
    *'A brand-new'*) fail "existing-only preview lists an added file: $out" ;;
esac
case $out in
    *'  brand-new'*) fail "existing-only file list includes an added file: $out" ;;
esac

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

# A deletion of a path the destination never had needs no pre-image: the
# apply drops the deletion, so the plan must not call the path missing.
new_dst delete-preview
out=$(git copy -n -v "$doomed_remove" "$root/delete-preview")
case $out in
    *'D doomed'*) ;;
    *) fail "delete-preview lacks the deletion: $out" ;;
esac
case $out in
    *'Missing from destination'*) fail "delete-preview calls the deletion missing: $out" ;;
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
out=$(git copy -n --history=full "$renamed" "$root/dependency")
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

# A destination file that differs from the source pre-image is 3-way merged,
# so changes to other lines still arrive even though a verbatim apply fails.
new_dst_file merge-3way merge-me "$(printf 'one\ntwo\nTHREE\nfour\nfive\nsix\nseven')"
check_status 0 git copy --catch-up=skip $existing_all "$merge_commit" "$root/merge-3way"
want=$(printf 'ONE\ntwo\nTHREE\nfour\nfive\nsix\nseven')
[ "$(cat "$root/merge-3way/merge-me")" = "$want" ] ||
    fail "merge-3way content: $(cat "$root/merge-3way/merge-me")"

# A conflicting commit is skipped, the commits after it still apply, and the
# destination is not left in the middle of an am session.
new_dst_file clash-skip clash "$(printf 'one\ndos\nthree')"
printf 'old\n' >"$root/clash-skip/other"
git -C "$root/clash-skip" add other
git -C "$root/clash-skip" commit -qm 'add other'
check_status 0 git copy --catch-up=skip --conflicts=skip $existing_all \
    "$clash_commit^..$other_update" "$root/clash-skip"
want='base
add clash
add other
update other'
[ "$(subjects "$root/clash-skip")" = "$want" ] ||
    fail "clash-skip subjects: $(subjects "$root/clash-skip")"
[ "$(cat "$root/clash-skip/clash")" = "$(printf 'one\ndos\nthree')" ] ||
    fail 'clash-skip applied part of the conflicting commit'
[ "$(cat "$root/clash-skip/other")" = new ] ||
    fail 'clash-skip did not copy the commit after the conflict'
[ ! -d "$(git -C "$root/clash-skip" rev-parse --absolute-git-dir)/rebase-apply" ] ||
    fail 'clash-skip left an am session'

# --conflicts=stop keeps the failed commit in place for manual resolution.
new_dst_file stop-on-conflict clash "$(printf 'one\ndos\nthree')"
printf 'old\n' >"$root/stop-on-conflict/other"
git -C "$root/stop-on-conflict" add other
git -C "$root/stop-on-conflict" commit -qm 'add other'
check_status 1 git copy --catch-up=skip --conflicts=stop $existing_all \
    "$clash_commit^..$other_update" "$root/stop-on-conflict"
[ -d "$(git -C "$root/stop-on-conflict" rev-parse --absolute-git-dir)/rebase-apply" ] ||
    fail 'stop-on-conflict did not leave an am session'
[ "$(cat "$root/stop-on-conflict/other")" = old ] ||
    fail 'stop-on-conflict copied a later commit'
git -C "$root/stop-on-conflict" am --abort >/dev/null 2>&1 ||
    fail 'stop-on-conflict am session could not be aborted'
# --conflicts=open hands the conflict to git conflicts and continues the am
# session once the resolver has staged the result.
fakebin=$root/fakebin
mkdir -p "$fakebin"
cat >"$fakebin/git-conflicts" <<'EOF'
#!/bin/sh
git checkout --theirs -- . 2>/dev/null || true
git add -A
EOF
chmod +x "$fakebin/git-conflicts"
new_dst_file conflicts-open clash "$(printf 'one\ndos\nthree')"
printf 'old\n' >"$root/conflicts-open/other"
git -C "$root/conflicts-open" add other
git -C "$root/conflicts-open" commit -qm 'add other'
check_status 0 env PATH="$fakebin:$PATH" git copy --catch-up=skip --conflicts=open $existing_all \
    "$clash_commit^..$other_update" "$root/conflicts-open"
want='base
add clash
add other
change the middle line
update other'
[ "$(subjects "$root/conflicts-open")" = "$want" ] ||
    fail "conflicts-open subjects: $(subjects "$root/conflicts-open")"
[ "$(cat "$root/conflicts-open/clash")" = "$(printf 'one\nTWO\nthree')" ] ||
    fail 'conflicts-open did not keep the resolved file'
[ "$(cat "$root/conflicts-open/other")" = new ] ||
    fail 'conflicts-open did not copy the commit after the conflict'
[ ! -d "$(git -C "$root/conflicts-open" rev-parse --absolute-git-dir)/rebase-apply" ] ||
    fail 'conflicts-open left an am session'

# Resolving a conflict back to the destination's version can leave the whole
# patch empty. am --continue refuses that ("No changes"), so git copy drops the
# commit instead of stopping, and later commits still apply.
oursbin=$root/oursbin
mkdir -p "$oursbin"
cat >"$oursbin/git-conflicts" <<'EOF'
#!/bin/sh
git checkout --ours -- . 2>/dev/null || true
git add -A
EOF
chmod +x "$oursbin/git-conflicts"
printf 'header\n    long\nbody\n' >"$src/empty-resolve"
git -C "$src" add empty-resolve
git -C "$src" commit -qm 'add empty-resolve'
printf "header2\n    long\nbody\n" >"$src/empty-resolve"
git -C "$src" commit -qam 'change the empty-resolve header'
empty_resolve=$(git -C "$src" rev-parse HEAD)
printf 'later\n' >"$src/empty-later"
git -C "$src" add empty-later
git -C "$src" commit -qm 'add empty-later'
empty_later=$(git -C "$src" rev-parse HEAD)
new_dst_file empty-resolve empty-resolve "$(printf 'header2\n    short\nbody')"
if ! out=$(env PATH="$oursbin:$PATH" git copy --catch-up=skip --conflicts=open \
    "$empty_resolve" "$empty_later" "$root/empty-resolve" 2>&1); then
    fail "empty-resolve failed: $out"
fi
want='base
add empty-resolve
add empty-later'
[ "$(subjects "$root/empty-resolve")" = "$want" ] ||
    fail "empty-resolve subjects: $(subjects "$root/empty-resolve")"
[ -e "$root/empty-resolve/empty-later" ] ||
    fail 'empty-resolve did not copy the commit after the empty one'
[ ! -d "$(git -C "$root/empty-resolve" rev-parse --absolute-git-dir)/rebase-apply" ] ||
    fail 'empty-resolve left an am session'
case $out in
    *'had no changes after resolving'*) ;;
    *) fail "empty-resolve did not report the dropped commit: $out" ;;
esac

# Quitting git conflicts with conflicts left aborts that commit and skips it,
# rather than leaving an am session behind, and later commits still apply.
noopbin=$root/noopbin
mkdir -p "$noopbin"
printf '#!/bin/sh\nexit 0\n' >"$noopbin/git-conflicts"
chmod +x "$noopbin/git-conflicts"
new_dst_file conflicts-unresolved clash "$(printf 'one\ndos\nthree')"
printf 'old\n' >"$root/conflicts-unresolved/other"
git -C "$root/conflicts-unresolved" add other
git -C "$root/conflicts-unresolved" commit -qm 'add other'
check_status 130 env PATH="$noopbin:$PATH" git copy --catch-up=skip \
    --conflicts=open $existing_all "$clash_commit^..$other_update" \
    "$root/conflicts-unresolved"
[ ! -d "$(git -C "$root/conflicts-unresolved" rev-parse --absolute-git-dir)/rebase-apply" ] ||
    fail 'conflicts-unresolved left an am session'
[ "$(cat "$root/conflicts-unresolved/clash")" = "$(printf 'one\ndos\nthree')" ] ||
    fail 'conflicts-unresolved applied the conflicting commit'
[ "$(cat "$root/conflicts-unresolved/other")" = new ] ||
    fail 'conflicts-unresolved did not copy the commit after the conflict'
want='base
add clash
add other
update other'
[ "$(subjects "$root/conflicts-unresolved")" = "$want" ] ||
    fail "conflicts-unresolved subjects: $(subjects "$root/conflicts-unresolved")"

# Ctrl-C stops the copy, aborts the am session, and does not start the next
# commit.
intbin=$root/intbin
mkdir -p "$intbin"
cat >"$intbin/git-conflicts" <<'EOF'
#!/bin/sh
gp=$(ps -o ppid= -p "$PPID" | tr -d ' ')
kill -INT "$gp"
exit 0
EOF
chmod +x "$intbin/git-conflicts"
new_dst_file conflicts-interrupt clash "$(printf 'one\ndos\nthree')"
printf 'old\n' >"$root/conflicts-interrupt/other"
git -C "$root/conflicts-interrupt" add other
git -C "$root/conflicts-interrupt" commit -qm 'add other'
check_status 130 env PATH="$intbin:$PATH" git copy --catch-up=skip \
    --conflicts=open $existing_all "$clash_commit^..$other_update" \
    "$root/conflicts-interrupt"
[ ! -d "$(git -C "$root/conflicts-interrupt" rev-parse --absolute-git-dir)/rebase-apply" ] ||
    fail 'conflicts-interrupt left an am session'
[ "$(cat "$root/conflicts-interrupt/clash")" = "$(printf 'one\ndos\nthree')" ] ||
    fail 'conflicts-interrupt applied the conflicting commit'
[ "$(cat "$root/conflicts-interrupt/other")" = old ] ||
    fail 'conflicts-interrupt started the next commit'
want='base
add clash
add other'
[ "$(subjects "$root/conflicts-interrupt")" = "$want" ] ||
    fail "conflicts-interrupt subjects: $(subjects "$root/conflicts-interrupt")"

# A commit that needs a file the destination never had can pull in the commit
# that added it, and names both commits and the added path.
printf 'dep\n' >"$src/dep"
git -C "$src" add dep
git -C "$src" commit -qm 'add dep'
dep_add=$(git -C "$src" rev-parse HEAD)
printf 'dep v2\n' >"$src/dep"
git -C "$src" commit -qam 'update dep'
dep_update=$(git -C "$src" rev-parse HEAD)

new_dst missing-include
if ! out=$(git copy --history=full "$dep_update" \
    "$root/missing-include" 2>&1); then
    fail "missing-include failed: $out"
fi
want='base
add dep
update dep'
[ "$(subjects "$root/missing-include")" = "$want" ] ||
    fail "missing-include subjects: $(subjects "$root/missing-include")"
[ "$(cat "$root/missing-include/dep")" = 'dep v2' ] ||
    fail 'missing-include did not update dep'
case $out in
    *'A dep'*) ;;
    *) fail "missing-include did not preview the addition: $out" ;;
esac
case $out in
    *"introduced by $(git -C "$src" show -s --format='%h %s' "$dep_add")"*) ;;
    *) fail "missing-include did not name the provider: $out" ;;
esac

# By default, a path introduced before the copy's base is added in one
# synthetic commit at its base version instead of copying its old history.
new_dst missing-base
dep_add_short=$(git -C "$src" show -s --format=%h "$dep_add")
if ! out=$(git copy "$dep_update" "$root/missing-base" 2>&1); then
    fail "missing-base failed: $out"
fi
want="base
git copy: add dep as of $dep_add_short
update dep"
[ "$(subjects "$root/missing-base")" = "$want" ] ||
    fail "missing-base subjects: $(subjects "$root/missing-base")"
[ "$(cat "$root/missing-base/dep")" = 'dep v2' ] ||
    fail 'missing-base did not update dep'
case $out in
    *"added dep as of $dep_add_short"*) ;;
    *) fail "missing-base did not report the synthetic add: $out" ;;
esac

# A path in a subdirectory is added the same way, which takes a tree for each
# directory above it.
mkdir -p "$src/conf/nested"
printf 'nested v1\n' >"$src/conf/nested/settings"
git -C "$src" add conf
git -C "$src" commit -qm 'add nested settings'
nested_add=$(git -C "$src" rev-parse HEAD)
printf 'nested v2\n' >"$src/conf/nested/settings"
git -C "$src" commit -qam 'update nested settings'
nested_update=$(git -C "$src" rev-parse HEAD)

new_dst nested-base
nested_add_short=$(git -C "$src" show -s --format=%h "$nested_add")
if ! out=$(git copy "$nested_update" "$root/nested-base" 2>&1); then
    fail "nested-base failed: $out"
fi
want="base
git copy: add conf/nested/settings as of $nested_add_short
update nested settings"
[ "$(subjects "$root/nested-base")" = "$want" ] ||
    fail "nested-base subjects: $(subjects "$root/nested-base")"
[ "$(cat "$root/nested-base/conf/nested/settings")" = 'nested v2' ] ||
    fail 'nested-base did not update conf/nested/settings'

# The dry run names the synthetic base instead of an ancestor to copy.
new_dst base-preview
out=$(git copy -n  "$dep_update" "$root/base-preview")
case $out in
    *"before the base; would be added as of $dep_add_short"*) ;;
    *) fail "base-preview did not describe the synthetic add: $out" ;;
esac

# The left side of a range is the base. An introduction before it becomes a
# synthetic commit at that point, and only commits after it are replayed.
printf 'snap v1\n' >"$src/snap"
git -C "$src" add snap
git -C "$src" commit -qm 'add snap long ago'
snap_add=$(git -C "$src" rev-parse HEAD)
printf 'snap v2\n' >"$src/snap"
git -C "$src" commit -qam 'snap v2 at base'
snap_base=$(git -C "$src" rev-parse HEAD)
printf 'snap v3\n' >"$src/snap"
git -C "$src" commit -qam 'snap v3 after base'
printf 'snap v4\n' >"$src/snap"
git -C "$src" commit -qam 'snap v4 after base'
snap_head=$(git -C "$src" rev-parse HEAD)
snap_base_short=$(git -C "$src" show -s --format=%h "$snap_base")
new_dst range-base
if ! out=$(git copy "$snap_base..$snap_head" \
    "$root/range-base" 2>&1); then
    fail "range-base failed: $out"
fi
want="base
git copy: add snap as of $snap_base_short
snap v3 after base
snap v4 after base"
[ "$(subjects "$root/range-base")" = "$want" ] ||
    fail "range-base subjects: $(subjects "$root/range-base")"
[ "$(cat "$root/range-base/snap")" = 'snap v4' ] ||
    fail 'range-base did not reach the final content'

# --base pins the version used for the synthetic add.
new_dst explicit-base
if ! out=$(git copy --catch-up=include --base="$snap_base" \
    "$snap_head" "$root/explicit-base" 2>&1); then
    fail "explicit-base failed: $out"
fi
want="base
git copy: add snap as of $snap_base_short
snap v3 after base
snap v4 after base"
[ "$(subjects "$root/explicit-base")" = "$want" ] ||
    fail "explicit-base subjects: $(subjects "$root/explicit-base")"
[ "$(cat "$root/explicit-base/snap")" = 'snap v4' ] ||
    fail 'explicit-base did not reach the final content'

# The kind policies still win: an addition they drop is not pulled in.
new_dst missing-filtered
if ! out=$(git copy --add=skip "$dep_update" \
    "$root/missing-filtered" 2>&1); then
    fail "missing-filtered failed: $out"
fi
[ ! -e "$root/missing-filtered/dep" ] ||
    fail 'missing-filtered added dep'
case $out in
    *'--add=skip excludes'*) ;;
    *) fail "missing-filtered did not blame the add policy: $out" ;;
esac

# Deleting a path the destination never had is already done; it must not pull
# in the commit that added the file just to delete it again.
printf 'gone\n' >"$src/gone"
git -C "$src" add gone
git -C "$src" commit -qm 'add gone'
git -C "$src" rm -q gone
git -C "$src" commit -qm 'remove gone'
gone_remove=$(git -C "$src" rev-parse HEAD)
new_dst delete-absent
check_status 0 git copy "$gone_remove" "$root/delete-absent"
[ ! -e "$root/delete-absent/gone" ] ||
    fail 'delete-absent created a file it should not have'
want='base'
[ "$(subjects "$root/delete-absent")" = "$want" ] ||
    fail "delete-absent subjects: $(subjects "$root/delete-absent")"

# A path can arrive through a rename, so the rename and the commit that added
# its source are pulled in as a chain.
printf 'r1\n' >"$src/oldr"
git -C "$src" add oldr
git -C "$src" commit -qm 'add oldr'
git -C "$src" mv oldr newr
git -C "$src" commit -qm 'rename oldr'
printf 'r2\n' >"$src/newr"
git -C "$src" commit -qam 'update newr'
rename_update=$(git -C "$src" rev-parse HEAD)
new_dst missing-rename
if ! out=$(git copy --history=full "$rename_update" \
    "$root/missing-rename" 2>&1); then
    fail "missing-rename failed: $out"
fi
want='base
add oldr
rename oldr
update newr'
[ "$(subjects "$root/missing-rename")" = "$want" ] ||
    fail "missing-rename subjects: $(subjects "$root/missing-rename")"
[ "$(cat "$root/missing-rename/newr")" = 'r2' ] ||
    fail 'missing-rename did not update newr'
[ -e "$root/missing-rename/oldr" ] &&
    fail 'missing-rename kept the rename source'

# A path created by a rename before the base is added under its new name
# without copying the old name or the rename itself.
new_dst missing-rename-base
rename_base=$(git -C "$src" rev-parse "$rename_update^")
rename_base_short=$(git -C "$src" show -s --format=%h "$rename_base")
if ! out=$(git copy "$rename_update" \
    "$root/missing-rename-base" 2>&1); then
    fail "missing-rename-base failed: $out"
fi
want="base
git copy: add newr as of $rename_base_short
update newr"
[ "$(subjects "$root/missing-rename-base")" = "$want" ] ||
    fail "missing-rename-base subjects: $(subjects "$root/missing-rename-base")"
[ "$(cat "$root/missing-rename-base/newr")" = 'r2' ] ||
    fail 'missing-rename-base did not update newr'
[ -e "$root/missing-rename-base/oldr" ] &&
    fail 'missing-rename-base kept the rename source'

# A destination file whose content matches an older source commit is caught up
# by replaying the commits that touch it, instead of merging the final change
# against the old version. Replaying is the default.
printf 'one\ntwo\nthree\nfour\nfive\nsix\n' >"$src/catchup"
git -C "$src" add catchup
git -C "$src" commit -qm 'add catchup'
printf 'one\nTWO\nthree\nfour\nfive\nsix\n' >"$src/catchup"
git -C "$src" commit -qam 'catchup v2'
printf 'one\nTWO\nthree\nfour\nFIVE\nsix\n' >"$src/catchup"
git -C "$src" commit -qam 'catchup v3'
catchup_v3=$(git -C "$src" rev-parse HEAD)
new_dst_file catchup-default catchup "$(printf 'one\ntwo\nthree\nfour\nfive\nsix')"
if ! out=$(git copy "$catchup_v3" "$root/catchup-default" 2>&1); then
    fail "catchup-default failed: $out"
fi
want='base
add catchup
catchup v2
catchup v3'
[ "$(subjects "$root/catchup-default")" = "$want" ] ||
    fail "catchup-default subjects: $(subjects "$root/catchup-default")"
want=$(printf 'one\nTWO\nthree\nfour\nFIVE\nsix')
[ "$(cat "$root/catchup-default/catchup")" = "$want" ] ||
    fail "catchup-default content: $(cat "$root/catchup-default/catchup")"
case $out in
    *'catchup v2'*) ;;
    *) fail "catchup-default did not preview the gap commit: $out" ;;
esac
case $out in
    *'Catching up changes catchup'*) ;;
    *) fail "catchup-default did not print the catch-up diff header: $out" ;;
esac
case $out in
    *-two*+TWO*) ;;
    *) fail "catchup-default did not print the catch-up diff: $out" ;;
esac

# A commit replayed only to catch a file up contributes just that file. Its
# other paths must not arrive without a policy question.
printf 'n1\n' >"$src/narrow"
git -C "$src" add narrow
git -C "$src" commit -qm 'add narrow'
printf 'n2\n' >"$src/narrow"
printf 'stray\n' >"$src/stray"
git -C "$src" add narrow stray
git -C "$src" commit -qm 'narrow v2 with stray'
printf 'n3\n' >"$src/narrow"
git -C "$src" commit -qam 'narrow v3'
narrow_v3=$(git -C "$src" rev-parse HEAD)
new_dst_file narrow-replay narrow n1
if ! out=$(printf 'y\n' | git copy $ask_all "$narrow_v3" \
    "$root/narrow-replay" 2>&1); then
    fail "narrow-replay failed: $out"
fi
[ ! -e "$root/narrow-replay/stray" ] ||
    fail 'narrow-replay copied a path only the replayed commit touched'
[ "$(cat "$root/narrow-replay/narrow")" = n3 ] ||
    fail 'narrow-replay did not catch narrow up'
want='base
add narrow
narrow v2 with stray
narrow v3'
[ "$(subjects "$root/narrow-replay")" = "$want" ] ||
    fail "narrow-replay subjects: $(subjects "$root/narrow-replay")"
case $out in
    *'A stray'*) fail 'narrow-replay previewed the unrelated path' ;;
esac

# A missing file with intermediate changes is caught up through them, not just
# created at its first version.
new_dst absent-chain
check_status 0 git copy --history=full --catch-up=include "$catchup_v3" \
    "$root/absent-chain"
want='base
add catchup
catchup v2
catchup v3'
[ "$(subjects "$root/absent-chain")" = "$want" ] ||
    fail "absent-chain subjects: $(subjects "$root/absent-chain")"
want=$(printf 'one\nTWO\nthree\nfour\nFIVE\nsix')
[ "$(cat "$root/absent-chain/catchup")" = "$want" ] ||
    fail "absent-chain content: $(cat "$root/absent-chain/catchup")"

# Answering no to the prompt leaves the gap commits out; the selected commit
# still applies on top of the destination's older version.
new_dst_file catchup-skip catchup "$(printf 'one\ntwo\nthree\nfour\nfive\nsix')"
check_status 0 git copy --catch-up=ask "$catchup_v3" "$root/catchup-skip" </dev/null
want='base
add catchup
catchup v3'
[ "$(subjects "$root/catchup-skip")" = "$want" ] ||
    fail "catchup-skip subjects: $(subjects "$root/catchup-skip")"
want=$(printf 'one\ntwo\nthree\nfour\nFIVE\nsix')
[ "$(cat "$root/catchup-skip/catchup")" = "$want" ] ||
    fail "catchup-skip content: $(cat "$root/catchup-skip/catchup")"

# --catch-up=skip is the strict form: a file behind the source blocks its commit.
new_dst_file catchup-strict catchup "$(printf 'one\ntwo\nthree\nfour\nfive\nsix')"
head_before=$(git -C "$root/catchup-strict" rev-parse HEAD)
check_status 0 git copy --catch-up=skip "$catchup_v3" "$root/catchup-strict"
[ "$(git -C "$root/catchup-strict" rev-parse HEAD)" = "$head_before" ] ||
    fail 'catchup-strict changed the destination'
want=$(printf 'one\ntwo\nthree\nfour\nfive\nsix')
[ "$(cat "$root/catchup-strict/catchup")" = "$want" ] ||
    fail 'catchup-strict changed the file'

# A commit named after a descendant is replayed to catch a path up with the
# changes the plan gave it, so the rest of that commit is not lost.
printf 'v1\n' >"$src/late-f"
printf 'h0\n' >"$src/late-h"
git -C "$src" add late-f late-h
git -C "$src" commit -qm 'add late files'
printf 'v2\n' >"$src/late-f"
printf 'h1\n' >"$src/late-h"
git -C "$src" commit -qam 'late parent'
late_parent=$(git -C "$src" rev-parse HEAD)
printf 'v3\n' >"$src/late-f"
git -C "$src" commit -qam 'late child'
late_child=$(git -C "$src" rev-parse HEAD)
new_dst late-catch-up
printf 'v1\n' >"$root/late-catch-up/late-f"
printf 'h0\n' >"$root/late-catch-up/late-h"
git -C "$root/late-catch-up" add late-f late-h
git -C "$root/late-catch-up" commit -qm 'add late files'
check_status 0 git copy --catch-up=include "$late_child" "$late_parent" \
    "$root/late-catch-up"
want='base
add late files
late parent
late child'
[ "$(subjects "$root/late-catch-up")" = "$want" ] ||
    fail "late-catch-up subjects: $(subjects "$root/late-catch-up")"
[ "$(cat "$root/late-catch-up/late-f")" = v3 ] ||
    fail 'late-catch-up did not reach the child version'
[ "$(cat "$root/late-catch-up/late-h")" = h1 ] ||
    fail 'late-catch-up lost the parent commit changes to another path'

# The same copy told to skip what is behind still keeps the planned changes
# of the commits it does copy.
new_dst late-catch-up-skip
printf 'v1\n' >"$root/late-catch-up-skip/late-f"
printf 'h0\n' >"$root/late-catch-up-skip/late-h"
git -C "$root/late-catch-up-skip" add late-f late-h
git -C "$root/late-catch-up-skip" commit -qm 'add late files'
check_status 0 git copy --catch-up=skip "$late_child" "$late_parent" \
    "$root/late-catch-up-skip"
[ "$(cat "$root/late-catch-up-skip/late-f")" = v2 ] ||
    fail 'late-catch-up-skip did not copy the parent alone'
[ "$(cat "$root/late-catch-up-skip/late-h")" = h1 ] ||
    fail 'late-catch-up-skip lost the parent changes after previewing the gap'

# A destination already holding the commit's result for a path needs no
# catch-up, even though that content is not the source parent.
new_dst_file already-applied catchup \
    "$(printf 'one\nTWO\nthree\nfour\nFIVE\nsix')"
head_before=$(git -C "$root/already-applied" rev-parse HEAD)
check_status 0 git copy "$catchup_v3" "$root/already-applied" </dev/null
[ "$(git -C "$root/already-applied" rev-parse HEAD)" = "$head_before" ] ||
    fail 'already-applied added a commit'

# A destination file already at a newer source state is not regressed by an
# older commit.
printf 'a1\n' >"$src/ahead"
git -C "$src" add ahead
git -C "$src" commit -qm 'add ahead'
printf 'a2\n' >"$src/ahead"
git -C "$src" commit -qam 'ahead v2'
ahead_v2=$(git -C "$src" rev-parse HEAD)
printf 'a3\n' >"$src/ahead"
git -C "$src" commit -qam 'ahead v3'
new_dst_file ahead-later ahead a3
head_before=$(git -C "$root/ahead-later" rev-parse HEAD)
check_status 0 git copy "$ahead_v2" "$root/ahead-later" </dev/null
[ "$(git -C "$root/ahead-later" rev-parse HEAD)" = "$head_before" ] ||
    fail 'ahead-later regressed the file'
[ "$(cat "$root/ahead-later/ahead")" = a3 ] ||
    fail 'ahead-later changed the newer content'

# A bare merge commit is refused instead of silently copying an ancestor.
git -C "$src" checkout -q -b merge-side "$c1"
echo side >"$src/side"
git -C "$src" add side
git -C "$src" commit -qm 'side commit'
git -C "$src" checkout -q -
echo mainline >"$src/mainline"
git -C "$src" add mainline
git -C "$src" commit -qm 'mainline commit'
git -C "$src" merge --no-ff -qm 'merge side' merge-side
merged=$(git -C "$src" rev-parse HEAD)
new_dst merge-target
head_before=$(git -C "$root/merge-target" rev-parse HEAD)
check_status 2 git copy "$merged" "$root/merge-target"
[ "$(git -C "$root/merge-target" rev-parse HEAD)" = "$head_before" ] ||
    fail 'merge-target changed'

# Asking about every kind asks about each path the destination lacks. Answering yes copies
# the new file along with the changes to files it already has.
new_dst_file new-ask-yes existing before
if ! out=$(printf 'y\n' | git copy $ask_all "$existing_update" \
    "$root/new-ask-yes" 2>&1); then
    fail "new-ask-yes failed: $out"
fi
[ -e "$root/new-ask-yes/brand-new" ] ||
    fail 'new-ask-yes did not copy the new file'
[ "$(cat "$root/new-ask-yes/existing")" = after ] ||
    fail 'new-ask-yes did not update the existing file'
case $out in
    *"does not have 'brand-new'"*) ;;
    *) fail "new-ask-yes did not name the new path: $out" ;;
esac
want='base
add existing
update existing and add brand-new'
[ "$(subjects "$root/new-ask-yes")" = "$want" ] ||
    fail "new-ask-yes subjects: $(subjects "$root/new-ask-yes")"

# Answering no still copies the rest of the commit.
new_dst_file new-ask-no existing before
if ! out=$(printf 'n\n' | git copy $ask_all "$existing_update" \
    "$root/new-ask-no" 2>&1); then
    fail "new-ask-no failed: $out"
fi
[ -e "$root/new-ask-no/brand-new" ] &&
    fail 'new-ask-no copied the declined file'
[ "$(cat "$root/new-ask-no/existing")" = after ] ||
    fail 'new-ask-no did not update the existing file'
want='base
add existing
update existing and add brand-new'
[ "$(subjects "$root/new-ask-no")" = "$want" ] ||
    fail "new-ask-no subjects: $(subjects "$root/new-ask-no")"

# An addition the destination already has is not new, so it asks nothing and
# keeps the destination's version.
new_dst_file new-ask-present existing before
echo keep >"$root/new-ask-present/brand-new"
git -C "$root/new-ask-present" add brand-new
git -C "$root/new-ask-present" commit -qm 'add brand-new'
if ! out=$(git copy $ask_all "$existing_update" \
    "$root/new-ask-present" </dev/null 2>&1); then
    fail "new-ask-present failed: $out"
fi
[ "$(cat "$root/new-ask-present/brand-new")" = keep ] ||
    fail 'new-ask-present replaced the existing file'
[ "$(cat "$root/new-ask-present/existing")" = after ] ||
    fail 'new-ask-present did not update the existing file'

# A commit whose only changes are declined new files is dropped without
# turning the run into an error, so a copy cursor can move past it. Enter
# takes the default, which is no, so it declines both paths.
new_dst new-ask-none
head_before=$(git -C "$root/new-ask-none" rev-parse HEAD)
if ! out=$(printf '\n\n' | git copy $ask_all "$mixed" \
    "$root/new-ask-none" 2>&1); then
    fail "new-ask-none failed: $out"
fi
[ "$(git -C "$root/new-ask-none" rev-parse HEAD)" = "$head_before" ] ||
    fail 'new-ask-none changed the destination'
[ -e "$root/new-ask-none/bin/tool" ] &&
    fail 'new-ask-none added bin/tool'
[ -e "$root/new-ask-none/notes/skip" ] &&
    fail 'new-ask-none added notes/skip'
prompts=$(printf '%s\n' "$out" | grep -c 'Copy it?' || true)
[ "$prompts" -eq 2 ] ||
    fail "new-ask-none asked $prompts times, want 2"
case $out in
    *'Copy it? [y/N/u/e]'*) ;;
    *) fail "new-ask-none did not show the no default: $out" ;;
esac
case $out in
    *'left these new paths out:'*'bin/tool'*'notes/skip'*) ;;
    *) fail "new-ask-none did not list the declined paths: $out" ;;
esac

# Answering yes makes it the default for the next question: the prompt changes
# to Y and Enter accepts without the answer being typed again.
new_dst new-ask-default
if ! out=$(printf 'y\n\n' | git copy $ask_all "$mixed" \
    "$root/new-ask-default" 2>&1); then
    fail "new-ask-default failed: $out"
fi
[ -e "$root/new-ask-default/bin/tool" ] ||
    fail 'new-ask-default did not add bin/tool'
[ -e "$root/new-ask-default/notes/skip" ] ||
    fail 'new-ask-default did not add notes/skip'
no_default=$(printf '%s\n' "$out" | grep -cF 'Copy it? [y/N/u/e]' || true)
[ "$no_default" -eq 1 ] ||
    fail "new-ask-default showed the no default $no_default times, want 1"
yes_default=$(printf '%s\n' "$out" | grep -cF 'Copy it? [Y/n/u/e]' || true)
[ "$yes_default" -eq 1 ] ||
    fail "new-ask-default showed the yes default $yes_default times, want 1"
want='base
add tool and notes'
[ "$(subjects "$root/new-ask-default")" = "$want" ] ||
    fail "new-ask-default subjects: $(subjects "$root/new-ask-default")"
[ ! -e "$(git -C "$root/new-ask-default" rev-parse --absolute-git-dir)/git-copy/state.sqlite" ] ||
    fail 'new-ask-default left progress behind after copying everything'

# An unrecognized answer is rejected and asked again, and u undoes the
# previous answer so it can be changed. Here bin/tool is first accepted and
# then declined from the second question.
new_dst new-ask-undo
head_before=$(git -C "$root/new-ask-undo" rev-parse HEAD)
if ! out=$(printf 'maybe\ny\nu\nn\nn\n' | git copy $ask_all "$mixed" \
    "$root/new-ask-undo" 2>&1); then
    fail "new-ask-undo failed: $out"
fi
[ "$(git -C "$root/new-ask-undo" rev-parse HEAD)" = "$head_before" ] ||
    fail 'new-ask-undo changed the destination'
[ -e "$root/new-ask-undo/bin/tool" ] &&
    fail 'new-ask-undo added the undone path'
[ -e "$root/new-ask-undo/notes/skip" ] &&
    fail 'new-ask-undo added the declined path'
case $out in
    *'Please answer y, n, u, or e.'*) ;;
    *) fail "new-ask-undo did not reject the invalid answer: $out" ;;
esac
case $out in
    *'going back to the previous question'*) ;;
    *) fail "new-ask-undo did not go back: $out" ;;
esac
prompts=$(printf '%s\n' "$out" | grep -c 'Copy it?' || true)
[ "$prompts" -eq 5 ] ||
    fail "new-ask-undo asked $prompts times, want 5"

# There is nothing to undo at the first question, so it asks again.
new_dst new-ask-undo-first
if ! out=$(printf 'u\ny\nn\n' | git copy $ask_all "$mixed" \
    "$root/new-ask-undo-first" 2>&1); then
    fail "new-ask-undo-first failed: $out"
fi
[ -e "$root/new-ask-undo-first/bin/tool" ] ||
    fail 'new-ask-undo-first did not copy the accepted path'
[ -e "$root/new-ask-undo-first/notes/skip" ] &&
    fail 'new-ask-undo-first copied the declined path'
case $out in
    *'Nothing to undo.'*) ;;
    *) fail "new-ask-undo-first did not explain the failed undo: $out" ;;
esac

# Undoing repeatedly walks back through the earlier questions.
mkdir -p "$src/undo"
printf 'a\n' >"$src/undo/a"
printf 'b\n' >"$src/undo/b"
printf 'c\n' >"$src/undo/c"
git -C "$src" add undo
git -C "$src" commit -qm 'add three undo paths'
undo_three=$(git -C "$src" rev-parse HEAD)
new_dst new-ask-undo-twice
head_before=$(git -C "$root/new-ask-undo-twice" rev-parse HEAD)
if ! out=$(printf 'y\ny\nu\nu\nn\nn\nn\n' | git copy $ask_all "$undo_three" \
    "$root/new-ask-undo-twice" 2>&1); then
    fail "new-ask-undo-twice failed: $out"
fi
[ "$(git -C "$root/new-ask-undo-twice" rev-parse HEAD)" = "$head_before" ] ||
    fail 'new-ask-undo-twice changed the destination'
for path in a b c; do
    [ ! -e "$root/new-ask-undo-twice/undo/$path" ] ||
        fail "new-ask-undo-twice added undo/$path"
done
prompts=$(printf '%s\n' "$out" | grep -c 'Copy it?' || true)
[ "$prompts" -eq 7 ] ||
    fail "new-ask-undo-twice asked $prompts times, want 7"

# Undoing a question asked while pulling in a commit from before the copy
# restarts that commit's questions. The undone answer and the ones after it
# must be asked again, and the commit's other changes must not sneak in
# unfiltered.
printf 'shared v1\n' >"$src/shared"
git -C "$src" add shared
git -C "$src" commit -qm 'add shared'
printf 'shared v2\n' >"$src/shared"
printf 'a\n' >"$src/asked-a"
printf 'b\n' >"$src/asked-b"
printf 'needed\n' >"$src/z-needed"
git -C "$src" add shared asked-a asked-b z-needed
git -C "$src" commit -qm 'add asked files and z-needed'
undo_dep_provider=$(git -C "$src" rev-parse HEAD)
printf 'needed v2\n' >"$src/z-needed"
git -C "$src" commit -qam 'consume z-needed'
undo_dep_consumer=$(git -C "$src" rev-parse HEAD)

new_dst_file new-ask-undo-dep shared 'shared v1'
if ! out=$(printf 'y\nn\nu\ny\nn\n' | git copy $ask_all --history=full \
    "$undo_dep_consumer" "$root/new-ask-undo-dep" 2>&1); then
    fail "new-ask-undo-dep failed: $out"
fi
[ "$(cat "$root/new-ask-undo-dep/z-needed")" = 'needed v2' ] ||
    fail 'new-ask-undo-dep did not copy the consumer change'
[ -e "$root/new-ask-undo-dep/asked-a" ] ||
    fail 'new-ask-undo-dep did not copy the path accepted after the undo'
[ -e "$root/new-ask-undo-dep/asked-b" ] &&
    fail 'new-ask-undo-dep copied the declined path'
want='base
add shared
add asked files and z-needed
consume z-needed'
[ "$(subjects "$root/new-ask-undo-dep")" = "$want" ] ||
    fail "new-ask-undo-dep subjects: $(subjects "$root/new-ask-undo-dep")"
case $out in
    *'going back to the previous question'*) ;;
    *) fail "new-ask-undo-dep did not go back: $out" ;;
esac
prompts=$(printf '%s\n' "$out" | grep -c 'Copy it?' || true)
[ "$prompts" -eq 5 ] ||
    fail "new-ask-undo-dep asked $prompts times, want 5"

# Accepting a change to a path the destination lacks also pulls in the commit
# that adds it, without a second catch-up prompt.
new_dst new-ask-missing
if ! out=$(printf 'y\n' | git copy $ask_all --history=full "$dep_update" \
    "$root/new-ask-missing" 2>&1); then
    fail "new-ask-missing failed: $out"
fi
[ "$(cat "$root/new-ask-missing/dep")" = 'dep v2' ] ||
    fail 'new-ask-missing did not catch dep up'
want='base
add dep
update dep'
[ "$(subjects "$root/new-ask-missing")" = "$want" ] ||
    fail "new-ask-missing subjects: $(subjects "$root/new-ask-missing")"
prompts=$(printf '%s\n' "$out" | grep -c 'Copy it?' || true)
[ "$prompts" -eq 1 ] ||
    fail "new-ask-missing asked $prompts times, want 1"

# Declining it leaves the commit out and still succeeds.
new_dst new-ask-missing-no
head_before=$(git -C "$root/new-ask-missing-no" rev-parse HEAD)
if ! out=$(printf 'n\n' | git copy $ask_all "$dep_update" \
    "$root/new-ask-missing-no" 2>&1); then
    fail "new-ask-missing-no failed: $out"
fi
[ "$(git -C "$root/new-ask-missing-no" rev-parse HEAD)" = "$head_before" ] ||
    fail 'new-ask-missing-no changed the destination'
[ ! -e "$root/new-ask-missing-no/dep" ] ||
    fail 'new-ask-missing-no added dep'

# A rename whose source the destination already has creates no new path, so
# it is copied without asking.
new_dst_file new-ask-rename existing after
if ! out=$(git copy $ask_all "$existing_rename" \
    "$root/new-ask-rename" </dev/null 2>&1); then
    fail "new-ask-rename failed: $out"
fi
[ -e "$root/new-ask-rename/existing" ] &&
    fail 'new-ask-rename kept the rename source'
[ "$(cat "$root/new-ask-rename/renamed-existing")" = after ] ||
    fail 'new-ask-rename did not create the target'
case $out in
    *'Copy it?'*) fail "new-ask-rename asked about an existing source: $out" ;;
esac

# A rename whose source the destination never had is still a new path, and
# declining it leaves both sides alone.
new_dst new-ask-rename-fresh-no
head_before=$(git -C "$root/new-ask-rename-fresh-no" rev-parse HEAD)
if ! out=$(printf 'n\n' | git copy $ask_all --history=full "$renamed" \
    "$root/new-ask-rename-fresh-no" 2>&1); then
    fail "new-ask-rename-fresh-no failed: $out"
fi
[ "$(git -C "$root/new-ask-rename-fresh-no" rev-parse HEAD)" = "$head_before" ] ||
    fail 'new-ask-rename-fresh-no changed the destination'
[ -e "$root/new-ask-rename-fresh-no/old.txt" ] &&
    fail 'new-ask-rename-fresh-no added the rename source'
[ -e "$root/new-ask-rename-fresh-no/new.txt" ] &&
    fail 'new-ask-rename-fresh-no created the target'
case $out in
    *"renaming 'old.txt'"*) ;;
    *) fail "new-ask-rename-fresh-no did not describe the rename: $out" ;;
esac

# A rename whose source the destination never had pulls in the commit that
# adds the source, without a separate catch-up question.
new_dst new-ask-rename-fresh
if ! out=$(printf 'y\n' | git copy $ask_all --history=full "$renamed" \
    "$root/new-ask-rename-fresh" 2>&1); then
    fail "new-ask-rename-fresh failed: $out"
fi
[ -e "$root/new-ask-rename-fresh/old.txt" ] &&
    fail 'new-ask-rename-fresh kept the rename source'
[ "$(cat "$root/new-ask-rename-fresh/new.txt")" = old ] ||
    fail 'new-ask-rename-fresh did not create the target'
want='base
add old
rename old'
[ "$(subjects "$root/new-ask-rename-fresh")" = "$want" ] ||
    fail "new-ask-rename-fresh subjects: $(subjects "$root/new-ask-rename-fresh")"

# In base mode the source a rename predates the copy is synthesized under its
# old name at the base, and only the rename itself is replayed.
new_dst new-ask-rename-base
old_add_short=$(git -C "$src" show -s --format=%h "$old_add")
if ! out=$(printf 'y\n' | git copy $ask_all "$renamed" \
    "$root/new-ask-rename-base" 2>&1); then
    fail "new-ask-rename-base failed: $out"
fi
want="base
git copy: add old.txt as of $old_add_short
rename old"
[ "$(subjects "$root/new-ask-rename-base")" = "$want" ] ||
    fail "new-ask-rename-base subjects: $(subjects "$root/new-ask-rename-base")"
[ -e "$root/new-ask-rename-base/old.txt" ] &&
    fail 'new-ask-rename-base kept the rename source'
[ "$(cat "$root/new-ask-rename-base/new.txt")" = old ] ||
    fail 'new-ask-rename-base did not create the target'

# Pressing e shows the content the new path would get without answering. The
# editor is a real command, and whatever it saves is thrown away.
new_dst new-ask-edit
preview_editor=$root/preview-editor
cat >"$preview_editor" <<EOF
#!/bin/sh
set -e
cp "\$1" "$root/previewed"
echo edited >>"\$1"
: >"$root/edited"
EOF
chmod +x "$preview_editor"
rm -f "$root/previewed" "$root/edited"
if ! out=$(printf 'e\ny\nn\n' | env GIT_EDITOR="$preview_editor" \
    git copy $ask_all "$mixed" "$root/new-ask-edit" 2>&1); then
    fail "new-ask-edit failed: $out"
fi
[ -e "$root/edited" ] ||
    fail 'new-ask-edit could not edit the preview'
[ "$(cat "$root/previewed")" = tool ] ||
    fail 'new-ask-edit did not preview the new file'
[ "$(cat "$root/new-ask-edit/bin/tool")" = tool ] ||
    fail 'new-ask-edit used the edited preview'
[ -e "$root/new-ask-edit/notes/skip" ] &&
    fail 'new-ask-edit copied the declined path'
case $out in
    *'previewing bin/tool'*'edits are discarded'*) ;;
    *) fail "new-ask-edit did not explain the preview: $out" ;;
esac
case $out in
    *'Copy it? [y/N/u/e]'*) ;;
    *) fail "new-ask-edit did not offer e: $out" ;;
esac

# A rename's preview shows the target's content, not the source it leaves
# behind.
new_dst new-ask-edit-rename
rm -f "$root/previewed"
if ! out=$(printf 'e\ny\n' | env GIT_EDITOR="$preview_editor" \
    git copy $ask_all "$renamed" "$root/new-ask-edit-rename" 2>&1); then
    fail "new-ask-edit-rename failed: $out"
fi
[ "$(cat "$root/previewed")" = old ] ||
    fail 'new-ask-edit-rename did not preview the renamed file'
[ "$(cat "$root/new-ask-edit-rename/new.txt")" = old ] ||
    fail 'new-ask-edit-rename did not copy the renamed file'
[ -e "$root/new-ask-edit-rename/old.txt" ] &&
    fail 'new-ask-edit-rename kept the rename source'

# A change to a path the destination lacks previews the version it would get.
new_dst new-ask-edit-modify
rm -f "$root/previewed"
if ! out=$(printf 'e\ny\n' | env GIT_EDITOR="$preview_editor" \
    git copy $ask_all "$dep_update" "$root/new-ask-edit-modify" 2>&1); then
    fail "new-ask-edit-modify failed: $out"
fi
[ "$(cat "$root/previewed")" = 'dep v2' ] ||
    fail 'new-ask-edit-modify did not preview the changed file'
[ "$(cat "$root/new-ask-edit-modify/dep")" = 'dep v2' ] ||
    fail 'new-ask-edit-modify did not copy the change'

# A declined path is remembered for the destination, so a later copy leaves it
# out without asking, even if the file changes.
printf 'remembered\n' >"$src/remember-me"
git -C "$src" add remember-me
git -C "$src" commit -qm 'add remember-me'
remembered_add=$(git -C "$src" rev-parse HEAD)

new_dst new-ask-remember
if ! out=$(printf 'n\n' | git copy $ask_all "$remembered_add" \
    "$root/new-ask-remember" 2>&1); then
    fail "new-ask-remember failed: $out"
fi
[ ! -e "$root/new-ask-remember/remember-me" ] ||
    fail 'new-ask-remember copied a declined path'
refusals=$(git -C "$root/new-ask-remember" rev-parse --absolute-git-dir)/git-copy/state.sqlite
[ -f "$refusals" ] || fail 'new-ask-remember did not save the refusal'
[ "$(sqlite3 -init /dev/null -batch -noheader -list "$refusals" "SELECT path FROM refused")" = remember-me ] ||
    fail 'new-ask-remember did not list the refused path'

if ! out=$(git copy $ask_all "$remembered_add" "$root/new-ask-remember" \
    </dev/null 2>&1); then
    fail "new-ask-remember repeat failed: $out"
fi
case $out in
    *'Copy it?'*) fail 'new-ask-remember asked again about the refused path' ;;
esac
case $out in
    *'remember-me (remembered)'*) ;;
    *) fail "new-ask-remember did not mark the refused path: $out" ;;
esac

# The memory is per path, not per content: a later change is still left out.
printf 'changed\n' >"$src/remember-me"
git -C "$src" commit -qam 'change remember-me'
remembered_change=$(git -C "$src" rev-parse HEAD)
if ! out=$(git copy $ask_all "$remembered_change" "$root/new-ask-remember" \
    </dev/null 2>&1); then
    fail "new-ask-remember change failed: $out"
fi
case $out in
    *'Copy it?'*) fail 'new-ask-remember asked after the refused file changed' ;;
esac
[ ! -e "$root/new-ask-remember/remember-me" ] ||
    fail 'new-ask-remember copied the changed refused path'

# With only additions asking, a refused path must not block the rest of a
# commit that also changes a path the destination has.
printf 'refused\n' >"$src/refused-mixed"
git -C "$src" add refused-mixed
git -C "$src" commit -qm 'add refused-mixed'
refused_mixed_add=$(git -C "$src" rev-parse HEAD)
printf 'keep\n' >"$src/keep-wanted"
git -C "$src" add keep-wanted
git -C "$src" commit -qm 'add keep-wanted'
printf 'keep v2\n' >"$src/keep-wanted"
printf 'refused v2\n' >"$src/refused-mixed"
git -C "$src" add keep-wanted refused-mixed
git -C "$src" commit -qm 'change refused and wanted'
mixed_refused=$(git -C "$src" rev-parse HEAD)

new_dst_file mixed-refused keep-wanted keep
if ! out=$(printf 'n\n' | git copy --add=ask "$refused_mixed_add" \
    "$root/mixed-refused" 2>&1); then
    fail "mixed-refused setup failed: $out"
fi
if ! out=$(git copy --add=ask "$mixed_refused" "$root/mixed-refused" 2>&1); then
    fail "mixed-refused failed: $out"
fi
want='base
add keep-wanted
change refused and wanted'
[ "$(subjects "$root/mixed-refused")" = "$want" ] ||
    fail "mixed-refused subjects: $(subjects "$root/mixed-refused")"
[ "$(cat "$root/mixed-refused/keep-wanted")" = 'keep v2' ] ||
    fail 'mixed-refused did not copy the wanted change'
[ -e "$root/mixed-refused/refused-mixed" ] &&
    fail 'mixed-refused copied the refused path'
case $out in
    *'skipped'*) fail "mixed-refused skipped a commit: $out" ;;
esac
case $out in
    *'refused-mixed (remembered)'*) ;;
    *) fail "mixed-refused did not report the refused path: $out" ;;
esac

# The same holds for a rename whose source stays out: the other rename in the
# commit still applies.
printf 'keep\n' >"$src/old-keep"
printf 'refused\n' >"$src/old-refused"
git -C "$src" add old-keep old-refused
git -C "$src" commit -qm 'add renamable files'
renamable_add=$(git -C "$src" rev-parse HEAD)
git -C "$src" mv old-keep new-keep
git -C "$src" mv old-refused new-refused
git -C "$src" commit -qm 'rename both files'
renamed_both=$(git -C "$src" rev-parse HEAD)

new_dst mixed-rename
printf 'keep\n' >"$root/mixed-rename/old-keep"
git -C "$root/mixed-rename" add old-keep
git -C "$root/mixed-rename" commit -qm 'add old-keep'
if ! out=$(printf 'n\n' | git copy --add=ask "$renamable_add" \
    "$root/mixed-rename" 2>&1); then
    fail "mixed-rename setup failed: $out"
fi
if ! out=$(git copy --add=ask "$renamed_both" "$root/mixed-rename" 2>&1); then
    fail "mixed-rename failed: $out"
fi
[ -e "$root/mixed-rename/new-keep" ] ||
    fail 'mixed-rename did not copy the wanted rename'
[ -e "$root/mixed-rename/old-keep" ] &&
    fail 'mixed-rename kept the rename source'
[ -e "$root/mixed-rename/new-refused" ] &&
    fail 'mixed-rename created the refused target'
case $out in
    *'skipped'*) fail "mixed-rename skipped a commit: $out" ;;
esac

# A refusal made while the copy is already applying must not take the rest of
# the commit down either. The file's history is before the copy's base, so the
# question comes from the synthetic add and not from the plan.
printf 'refused\n' >"$src/pre-base-refused"
git -C "$src" add pre-base-refused
git -C "$src" commit -qm 'add pre-base-refused'
printf 'keep\n' >"$src/kept-wanted"
git -C "$src" add kept-wanted
git -C "$src" commit -qm 'add kept-wanted'
printf 'refused v2\n' >"$src/pre-base-refused"
printf 'keep v2\n' >"$src/kept-wanted"
git -C "$src" add pre-base-refused kept-wanted
git -C "$src" commit -qm 'change pre-base-refused and kept-wanted'
pre_base_change=$(git -C "$src" rev-parse HEAD)

new_dst_file apply-time-ask kept-wanted keep
if ! out=$(printf 'n\n' | git copy --add=ask "$pre_base_change" \
    "$root/apply-time-ask" 2>&1); then
    fail "apply-time-ask failed: $out"
fi
[ "$(cat "$root/apply-time-ask/kept-wanted")" = 'keep v2' ] ||
    fail 'apply-time-ask did not copy the wanted change'
[ -e "$root/apply-time-ask/pre-base-refused" ] &&
    fail 'apply-time-ask copied the refused path'
case $out in
    *'skipped'*) fail "apply-time-ask skipped a commit: $out" ;;
esac
case $out in
    *'pre-base-refused'*) ;;
    *) fail "apply-time-ask did not report the left-out path: $out" ;;
esac

# --add=skip leaves the path out the same way instead of skipping the commit.
new_dst_file apply-time-skip kept-wanted keep
if ! out=$(git copy --add=skip "$pre_base_change" \
    "$root/apply-time-skip" 2>&1); then
    fail "apply-time-skip failed: $out"
fi
[ "$(cat "$root/apply-time-skip/kept-wanted")" = 'keep v2' ] ||
    fail 'apply-time-skip did not copy the wanted change'
[ -e "$root/apply-time-skip/pre-base-refused" ] &&
    fail 'apply-time-skip copied the skipped path'
case $out in
    *'skipped'*) fail "apply-time-skip skipped a commit: $out" ;;
esac

# A provider that already applied can fail to supply a path because the change
# that would create it was itself left out. The consumer's other paths must
# still apply instead of the whole commit being skipped.
printf 'orig\n' >"$src/provider-orig"
git -C "$src" add provider-orig
git -C "$src" commit -qm 'add provider-orig'
provider_orig_add=$(git -C "$src" rev-parse HEAD)
printf 'keep\n' >"$src/provider-kept"
git -C "$src" add provider-kept
git -C "$src" commit -qm 'add provider-kept'
printf 'keep v2\n' >"$src/provider-kept"
git -C "$src" mv provider-orig provider-moved
git -C "$src" add provider-kept
git -C "$src" commit -qm 'rename provider-orig and change provider-kept'
provider_rename=$(git -C "$src" rev-parse HEAD)
printf 'keep v3\n' >"$src/provider-kept"
printf 'moved v2\n' >"$src/provider-moved"
git -C "$src" add provider-kept provider-moved
git -C "$src" commit -qm 'change provider-moved and provider-kept'
provider_change=$(git -C "$src" rev-parse HEAD)

new_dst_file provider-mixed provider-kept keep
if ! out=$(printf 'n\n' | git copy --add=ask "$provider_orig_add" \
    "$root/provider-mixed" 2>&1); then
    fail "provider-mixed setup failed: $out"
fi
if ! out=$(git copy --add=ask "$provider_rename" "$provider_change" \
    "$root/provider-mixed" 2>&1); then
    fail "provider-mixed failed: $out"
fi
[ "$(cat "$root/provider-mixed/provider-kept")" = 'keep v3' ] ||
    fail 'provider-mixed did not copy the wanted changes'
[ -e "$root/provider-mixed/provider-moved" ] &&
    fail 'provider-mixed copied the unsupplied path'
case $out in
    *'skipped'*) fail "provider-mixed skipped a commit: $out" ;;
esac

# A provider skipped while the copy applies blocks its consumer instead of
# crashing on the failure it returns.
printf 'base\n' >"$src/skip-provider-clash"
git -C "$src" add skip-provider-clash
git -C "$src" commit -qm 'add skip-provider-clash'
printf 'source\n' >"$src/skip-provider-clash"
printf 'dep\n' >"$src/skip-provider-dep"
git -C "$src" add skip-provider-clash skip-provider-dep
git -C "$src" commit -qm 'add skip-provider-dep and change clash'
printf 'dep v2\n' >"$src/skip-provider-dep"
printf 'keep\n' >"$src/skip-provider-kept"
git -C "$src" add skip-provider-dep skip-provider-kept
git -C "$src" commit -qm 'change skip-provider-dep and add kept'
skip_provider_tip=$(git -C "$src" rev-parse HEAD)

new_dst_file skip-provider skip-provider-kept keep
printf 'phone\n' >"$root/skip-provider/skip-provider-clash"
git -C "$root/skip-provider" add skip-provider-clash
git -C "$root/skip-provider" commit -qm 'phone clash'
got=0
out=$(git copy --history=full --conflicts=skip "$skip_provider_tip" \
    "$root/skip-provider" 2>&1) || got=$?
[ "$got" -eq 0 ] || fail "skip-provider exited $got, want 0"
case $out in
    *'Traceback'*) fail "skip-provider crashed: $out" ;;
esac
[ -e "$root/skip-provider/skip-provider-dep" ] &&
    fail 'skip-provider copied a path whose provider was skipped'
case $out in
    *'skipped 2 commit(s)'*) ;;
    *) fail "skip-provider did not skip both commits: $out" ;;
esac

# --fill=state sets a named path at the source revision in one new commit.
printf 'fill me\n' >"$src/fill-me"
git -C "$src" add fill-me
git -C "$src" commit -qm 'add fill-me'
fill_named_tip=$(git -C "$src" rev-parse HEAD)
new_dst fill-named
if ! out=$(git copy --fill=state --fill-path=fill-me \
    "$fill_named_tip" "$root/fill-named" 2>&1); then
    fail "fill-named failed: $out"
fi
[ "$(cat "$root/fill-named/fill-me")" = 'fill me' ] ||
    fail 'fill-named did not set the path'
[ "$(git -C "$root/fill-named" rev-list --count HEAD)" -eq 2 ] ||
    fail 'fill-named did not make exactly one commit'
case $out in
    *'Copy it?'*) fail 'fill-named prompted under the include policy' ;;
esac

# A named path is overwritten even when the destination version is not in the
# source history, because naming it is the request.
new_dst_file fill-update fill-target old
printf 'fill target v2\n' >"$src/fill-target"
git -C "$src" add fill-target
git -C "$src" commit -qm 'change fill-target'
fill_update_tip=$(git -C "$src" rev-parse HEAD)
if ! out=$(git copy --fill=state --fill-path=fill-target \
    "$fill_update_tip" "$root/fill-update" 2>&1); then
    fail "fill-update failed: $out"
fi
[ "$(cat "$root/fill-update/fill-target")" = 'fill target v2' ] ||
    fail 'fill-update did not update the path'

# --modify=skip leaves an existing path alone, and a fill never deletes.
printf 'fill target v3\n' >"$src/fill-target"
git -C "$src" commit -qam 'change fill-target again'
fill_skip_tip=$(git -C "$src" rev-parse HEAD)
if ! out=$(git copy --fill=state --fill-path=fill-target --modify=skip \
    "$fill_skip_tip" "$root/fill-update" 2>&1); then
    fail "fill-update skip failed: $out"
fi
[ "$(cat "$root/fill-update/fill-target")" = 'fill target v2' ] ||
    fail 'fill-update changed the path under --modify=skip'

# Without --fill-path, --fill=state takes the paths an earlier copy left out
# from the progress ledger. A refused path stays out, and the tip version of
# the rest arrives in one commit.
printf 'old\n' >"$src/fill-old"
git -C "$src" add fill-old
git -C "$src" commit -qm 'add fill-old'
fill_old_add=$(git -C "$src" rev-parse HEAD)
printf 'keep\n' >"$src/fill-kept"
git -C "$src" add fill-kept
git -C "$src" commit -qm 'add fill-kept'
git -C "$src" mv fill-old fill-new
printf 'keep v2\n' >"$src/fill-kept"
git -C "$src" add fill-kept
git -C "$src" commit -qm 'rename fill-old and change fill-kept'
fill_rename=$(git -C "$src" rev-parse HEAD)
printf 'old again\n' >"$src/fill-old"
git -C "$src" add fill-old
git -C "$src" commit -qm 'add fill-old again'
fill_again=$(git -C "$src" rev-parse HEAD)

new_dst_file fill-ledger fill-kept keep
if ! out=$(printf 'n\n' | git copy --add=ask "$fill_old_add" \
    "$root/fill-ledger" 2>&1); then
    fail "fill-ledger setup failed: $out"
fi
if ! out=$(git copy --add=ask "$fill_rename" "$fill_again" \
    "$root/fill-ledger" 2>&1); then
    fail "fill-ledger copy failed: $out"
fi
git -C "$root/fill-ledger" rev-parse HEAD >"$root/fill-ledger-head"
if ! out=$(git copy -n --fill=state --add=ask "$fill_again" \
    "$root/fill-ledger" </dev/null 2>&1); then
    fail "fill-ledger dry run failed: $out"
fi
case $out in
    *'Would fill 1 path'*'fill-new'*) ;;
    *) fail "fill-ledger dry run did not list fill-new: $out" ;;
esac
[ "$(git -C "$root/fill-ledger" rev-parse HEAD)" = \
    "$(cat "$root/fill-ledger-head")" ] ||
    fail 'fill-ledger dry run changed the destination'
if ! out=$(printf 'y\n' | git copy --fill=state --add=ask "$fill_again" \
    "$root/fill-ledger" 2>&1); then
    fail "fill-ledger failed: $out"
fi
[ "$(cat "$root/fill-ledger/fill-new")" = 'old' ] ||
    fail 'fill-ledger did not add the left-out path at the tip'
[ -e "$root/fill-ledger/fill-old" ] &&
    fail 'fill-ledger added the refused path'
case $out in
    *'fill-new'*'Copy it?'*) ;;
    *) fail "fill-ledger did not ask about fill-new: $out" ;;
esac

# A destination version the source history never had is left alone, unless the
# path is named.
printf 'guard src\n' >"$src/guard-src"
git -C "$src" add guard-src
git -C "$src" commit -qm 'add guard-src'
guard_src_add=$(git -C "$src" rev-parse HEAD)
printf 'keep\n' >"$src/guard-kept"
git -C "$src" add guard-kept
git -C "$src" commit -qm 'add guard-kept'
git -C "$src" mv guard-src guard
printf 'keep v2\n' >"$src/guard-kept"
git -C "$src" add guard-kept
git -C "$src" commit -qm 'rename guard-src and change guard-kept'
guard_rename=$(git -C "$src" rev-parse HEAD)

new_dst_file fill-guard guard-kept keep
printf 'phone only\n' >"$root/fill-guard/guard"
git -C "$root/fill-guard" add guard
git -C "$root/fill-guard" commit -qm 'phone guard'
if ! out=$(printf 'n\n' | git copy --add=ask "$guard_src_add" \
    "$root/fill-guard" 2>&1); then
    fail "fill-guard setup failed: $out"
fi
if ! out=$(git copy --add=ask "$guard_rename" "$root/fill-guard" 2>&1); then
    fail "fill-guard copy failed: $out"
fi
if ! out=$(git copy --fill=state --add=ask "$guard_rename" \
    "$root/fill-guard" 2>&1); then
    fail "fill-guard failed: $out"
fi
[ "$(cat "$root/fill-guard/guard")" = 'phone only' ] ||
    fail 'fill-guard overwrote the destination version'
if ! out=$(git copy --fill=state --fill-path=guard "$guard_rename" \
    "$root/fill-guard" 2>&1); then
    fail "fill-guard named failed: $out"
fi
[ "$(cat "$root/fill-guard/guard")" = 'guard src' ] ||
    fail 'fill-guard named did not overwrite the path'

# --forget asks about the path again, and a yes clears the memory.
if ! out=$(printf 'y\n' | git copy $ask_all --forget=remember-me \
    "$remembered_change" "$root/new-ask-remember" 2>&1); then
    fail "new-ask-remember forget failed: $out"
fi
[ "$(cat "$root/new-ask-remember/remember-me")" = changed ] ||
    fail 'new-ask-remember --forget did not copy the path'
[ -z "$(sqlite3 -init /dev/null -batch -noheader -list "$refusals" "SELECT path FROM refused")" ] ||
    fail 'new-ask-remember --forget kept the refusal'

# The default include policy still copies a remembered path without asking.
printf 'include me\n' >"$src/include-me"
git -C "$src" add include-me
git -C "$src" commit -qm 'add include-me'
include_me=$(git -C "$src" rev-parse HEAD)
new_dst new-ask-remember-include
if ! out=$(printf 'n\n' | git copy $ask_all "$include_me" \
    "$root/new-ask-remember-include" 2>&1); then
    fail "new-ask-remember-include failed: $out"
fi
[ ! -e "$root/new-ask-remember-include/include-me" ] ||
    fail 'new-ask-remember-include copied the refused path'
check_status 0 git copy "$include_me" "$root/new-ask-remember-include"
[ -e "$root/new-ask-remember-include/include-me" ] ||
    fail 'include did not copy a refused path'

# Undoing a refusal clears it, so the same pass can accept the path.
mkdir -p "$src/remember-undo"
printf 'a\n' >"$src/remember-undo/a"
printf 'b\n' >"$src/remember-undo/b"
git -C "$src" add remember-undo
git -C "$src" commit -qm 'add two remembered paths'
remember_undo=$(git -C "$src" rev-parse HEAD)
new_dst new-ask-remember-undo
if ! out=$(printf 'n\nu\ny\nn\n' | git copy $ask_all "$remember_undo" \
    "$root/new-ask-remember-undo" 2>&1); then
    fail "new-ask-remember-undo failed: $out"
fi
[ -e "$root/new-ask-remember-undo/remember-undo/a" ] ||
    fail 'new-ask-remember-undo did not copy the path accepted after the undo'
[ -e "$root/new-ask-remember-undo/remember-undo/b" ] &&
    fail 'new-ask-remember-undo copied the declined path'
refusals=$(git -C "$root/new-ask-remember-undo" rev-parse --absolute-git-dir)/git-copy/state.sqlite
[ "$(sqlite3 -init /dev/null -batch -noheader -list "$refusals" "SELECT path FROM refused")" = remember-undo/b ] ||
    fail 'new-ask-remember-undo did not remember the declined path'

# --forget-all clears the memory before the copy asks again.
if ! out=$(printf 'n\n' | git copy $ask_all --forget-all "$remember_undo" \
    "$root/new-ask-remember-undo" 2>&1); then
    fail "new-ask-remember-undo forget-all failed: $out"
fi
case $out in
    *'Copy it?'*) ;;
    *) fail '--forget-all did not ask about the remembered path again' ;;
esac
case $out in
    *'(remembered)'*) fail '--forget-all kept the remembered marker' ;;
esac

# Old refused.json and progress files are migrated to state.sqlite.
printf 'legacy refused\n' >"$src/legacy-refused"
git -C "$src" add legacy-refused
git -C "$src" commit -qm 'add legacy-refused'
legacy_refused_commit=$(git -C "$src" rev-parse HEAD)
new_dst legacy-state-dst
state_dir=$(git -C "$root/legacy-state-dst" rev-parse --absolute-git-dir)/git-copy
mkdir -p "$state_dir"
printf '{"refused": ["legacy-refused"]}\n' >"$state_dir/refused.json"
if ! out=$(git copy $ask_all "$legacy_refused_commit" \
    "$root/legacy-state-dst" </dev/null 2>&1); then
    fail "legacy-state migration failed: $out"
fi
case $out in
    *'legacy-refused (remembered)'*) ;;
    *) fail "legacy-state did not honor migrated refusal: $out" ;;
esac
[ ! -e "$state_dir/refused.json" ] ||
    fail 'legacy refused.json was not removed after migration'
[ "$(sqlite3 -init /dev/null -batch -noheader -list "$state_dir/state.sqlite" \
    "SELECT path FROM refused")" = legacy-refused ] ||
    fail 'legacy refusal was not imported into state.sqlite'

new_dst legacy-progress-dst
progress_dir=$(git -C "$root/legacy-progress-dst" rev-parse --absolute-git-dir)/git-copy
mkdir -p "$progress_dir"
legacy_dst_head=$(git -C "$root/legacy-progress-dst" rev-parse HEAD)
printf 'legacy fill\n' >"$src/legacy-fill"
git -C "$src" add legacy-fill
git -C "$src" commit -qm 'add legacy-fill'
legacy_fill_commit=$(git -C "$src" rev-parse HEAD)
printf 'sig\tbogus\ncommit\t%s\t%s\nomitted\t1\n' \
    "$legacy_fill_commit" "$legacy_dst_head" >"$progress_dir/progress"
# A dry run reads legacy progress without migrating or deleting it.
check_status 0 git copy -n --fill=state --fill-path=legacy-fill \
    "$legacy_fill_commit" "$root/legacy-progress-dst"
[ -f "$progress_dir/progress" ] ||
    fail 'dry run migrated legacy progress'
[ ! -e "$progress_dir/state.sqlite" ] ||
    fail 'dry run created state.sqlite from legacy progress'
if ! out=$(git copy --fill=state --fill-path=legacy-fill \
    "$legacy_fill_commit" "$root/legacy-progress-dst" 2>&1); then
    fail "legacy-progress migration failed: $out"
fi
[ "$(cat "$root/legacy-progress-dst/legacy-fill")" = 'legacy fill' ] ||
    fail 'legacy-progress migration lost the filled path'
[ ! -e "$progress_dir/progress" ] ||
    fail 'legacy progress was not removed after migration'
[ "$(sqlite3 -init /dev/null -batch -noheader -list "$progress_dir/state.sqlite" \
    "SELECT sha || ' ' || dest FROM commits")" = \
    "$legacy_fill_commit $legacy_dst_head" ] ||
    fail 'legacy progress commit was not imported into state.sqlite'
[ "$(sqlite3 -init /dev/null -batch -noheader -list "$progress_dir/state.sqlite" \
    "SELECT value FROM meta WHERE key = 'omitted'")" = 1 ] ||
    fail 'legacy progress omitted flag was not imported'

# A dry run honors the memory and names the paths it would leave out.
new_dst_file new-ask-remember-dry dep 'dep v2'
if ! out=$(printf 'n\n' | git copy $ask_all "$remembered_add" \
    "$root/new-ask-remember-dry" 2>&1); then
    fail "new-ask-remember-dry setup failed: $out"
fi
printf 'dep v3\n' >"$src/dep"
printf 'changed again\n' >"$src/remember-me"
git -C "$src" add dep remember-me
git -C "$src" commit -qm 'touch dep and remember-me'
remember_dry=$(git -C "$src" rev-parse HEAD)
out=$(git copy -n $ask_all "$remember_dry" "$root/new-ask-remember-dry" </dev/null)
case $out in
    *'Would leave out these refused paths (1):'*'remember-me'*) ;;
    *) fail "new-ask-remember-dry did not list the refused path: $out" ;;
esac
case $out in
    *'Copy it?'*) fail 'new-ask-remember-dry prompted' ;;
esac

# A dry run lists the paths it would ask about and does not read stdin.
new_dst_file new-ask-preview existing before
head_before=$(git -C "$root/new-ask-preview" rev-parse HEAD)
out=$(git copy -n $ask_all "$existing_update" "$root/new-ask-preview" </dev/null)
[ "$(git -C "$root/new-ask-preview" rev-parse HEAD)" = "$head_before" ] ||
    fail 'new-ask-preview changed the destination'
case $out in
    *'Would ask before copying these new paths (1):'*'brand-new'*) ;;
    *) fail "new-ask-preview did not list the new path: $out" ;;
esac
case $out in
    *'Copy it?'*) fail 'new-ask-preview prompted' ;;
esac

# A closed stdin is an error, not a silent decision to leave every path out.
new_dst new-ask-eof
head_before=$(git -C "$root/new-ask-eof" rev-parse HEAD)
got=0
git copy $ask_all "$only_new" "$root/new-ask-eof" </dev/null >/dev/null 2>&1 ||
    got=$?
[ "$got" -eq 2 ] ||
    fail "new-ask-eof exited $got, want 2"
[ "$(git -C "$root/new-ask-eof" rev-parse HEAD)" = "$head_before" ] ||
    fail 'new-ask-eof changed the destination'
[ ! -e "$root/new-ask-eof/only-new" ] ||
    fail 'new-ask-eof copied the new file'

# Progress is saved after each applied commit. After a Ctrl-C the same command
# resumes at the conflict: the commit copied before it is skipped, and the
# commits after it still apply.
printf 'old\n' >"$src/resume-a"
printf 'one\ndos\nthree\n' >"$src/resume-b"
git -C "$src" add resume-a resume-b
git -C "$src" commit -qm 'add resume files'
printf 'new\n' >"$src/resume-a"
git -C "$src" commit -qam 'resume first'
resume_first=$(git -C "$src" rev-parse HEAD)
printf 'one\nTWO\nthree\n' >"$src/resume-b"
git -C "$src" commit -qam 'resume conflict'
printf 'later\n' >"$src/resume-later"
git -C "$src" add resume-later
git -C "$src" commit -qm 'resume later'
resume_later=$(git -C "$src" rev-parse HEAD)

new_dst resume-progress
printf 'old\n' >"$root/resume-progress/resume-a"
printf 'one\ndosX\nthree\n' >"$root/resume-progress/resume-b"
git -C "$root/resume-progress" add resume-a resume-b
git -C "$root/resume-progress" commit -qm 'add resume files'

check_status 130 env PATH="$intbin:$PATH" git copy --catch-up=skip \
    --conflicts=open "$resume_first^..$resume_later" "$root/resume-progress"
want='base
add resume files
resume first'
[ "$(subjects "$root/resume-progress")" = "$want" ] ||
    fail "resume-progress interrupted subjects: $(subjects "$root/resume-progress")"
state=$(git -C "$root/resume-progress" rev-parse --absolute-git-dir)/git-copy/state.sqlite
[ -f "$state" ] || fail 'resume-progress did not save progress'

got=0
out=$(git copy -v --catch-up=skip --conflicts=skip \
    "$resume_first^..$resume_later" "$root/resume-progress" 2>&1) || got=$?
[ "$got" -eq 0 ] ||
    fail "resume-progress exited $got, want 0"
want='base
add resume files
resume first
resume later'
[ "$(subjects "$root/resume-progress")" = "$want" ] ||
    fail "resume-progress subjects: $(subjects "$root/resume-progress")"
[ "$(cat "$root/resume-progress/resume-a")" = new ] ||
    fail 'resume-progress lost the commit copied before the interruption'
[ "$(cat "$root/resume-progress/resume-b")" = "$(printf 'one\ndosX\nthree')" ] ||
    fail 'resume-progress changed the skipped path'
[ -e "$root/resume-progress/resume-later" ] ||
    fail 'resume-progress did not copy the later commit'
case $out in
    *'resume first is already copied'*) ;;
    *) fail "resume-progress did not skip the applied commit: $out" ;;
esac

# A saved answer about a path that git prints quoted survives the resume, so
# the next run copies the file without asking about it again.
quoted_tab=$(printf 'resume\ttab.txt')
printf 'one\ntwo\nthree\n' >"$src/quoted-clash"
git -C "$src" add quoted-clash
git -C "$src" commit -qm 'add quoted clash'
quoted_clash_base=$(git -C "$src" rev-parse HEAD)
printf 'one\nTWO\nthree\n' >"$src/quoted-clash"
git -C "$src" commit -qam 'change quoted clash'
printf 'tabbed\n' >"$src/$quoted_tab"
git -C "$src" add "$quoted_tab"
git -C "$src" commit -qm 'add quoted resume path'

new_dst quoted-resume
printf 'one\ndos\nthree\n' >"$root/quoted-resume/quoted-clash"
git -C "$root/quoted-resume" add quoted-clash
git -C "$root/quoted-resume" commit -qm 'add quoted clash'

got=0
out=$(printf 'y\n' | env PATH="$intbin:$PATH" git copy $ask_all \
    --conflicts=open "$quoted_clash_base..HEAD" "$root/quoted-resume" 2>&1) ||
    got=$?
[ "$got" -eq 130 ] || fail "quoted-resume interrupt exited $got: $out"
case $out in
    *'Copy it?'*) ;;
    *) fail "quoted-resume did not ask about the tab path: $out" ;;
esac
[ ! -e "$root/quoted-resume/$quoted_tab" ] ||
    fail 'quoted-resume applied the tab path before the interruption'

got=0
out=$(git copy $ask_all --conflicts=skip \
    "$quoted_clash_base..HEAD" "$root/quoted-resume" </dev/null 2>&1) || got=$?
[ "$got" -eq 0 ] || fail "quoted-resume resume exited $got: $out"
case $out in
    *'Copy it?'*) fail 'quoted-resume asked again about the saved tab path' ;;
esac
[ "$(cat "$root/quoted-resume/$quoted_tab")" = tabbed ] ||
    fail 'quoted-resume did not copy the tab path on the resume'

# Usage errors.
check_status 2 git copy "$root/dry-run"
check_status 2 git copy -1 "$root"
check_status 2 git copy -1 "$root/does-not-exist"
check_status 2 git copy --bogus -1 "$root/dry-run"
check_status 2 git copy --new=ask -1 "$root/dry-run"
check_status 2 git copy --existing-only -1 "$root/dry-run"
check_status 2 git copy --diff-filter=R -1 "$root/dry-run"
check_status 2 git copy --catch-up=bogus -1 "$root/dry-run"
check_status 2 git copy --history=bogus -1 "$root/dry-run"
check_status 2 git copy --base=bogus -1 "$root/dry-run"
check_status 2 git copy --history=full --base=HEAD -1 "$root/dry-run"
check_status 2 git copy --delete=bogus -1 "$root/dry-run"
check_status 2 git copy --delete=ask -1 "$root/dry-run"
check_status 2 git copy --add=existing -1 "$root/dry-run"
check_status 2 git copy --add=bogus -1 "$root/dry-run"
check_status 2 git copy --rename=bogus -1 "$root/dry-run"
check_status 2 git copy --copy=bogus -1 "$root/dry-run"
check_status 2 git copy --missing=bogus -1 "$root/dry-run"
check_status 2 git copy --modify=bogus -1 "$root/dry-run"
check_status 2 git copy --conflicts=bogus -1 "$root/dry-run"
check_status 2 git copy --stop-on-conflict -1 "$root/dry-run"
check_status 2 git copy -0 "$root/dry-run"

# A copy into the repository it reads from is refused rather than duplicating
# history inside it.
head_before=$(git -C "$src" rev-parse HEAD)
check_status 2 git copy -1 "$src"
[ "$(git -C "$src" rev-parse HEAD)" = "$head_before" ] ||
    fail 'self copy changed the source'

# A destination with uncommitted changes is refused before any path question
# is asked, and without leaving progress behind.
new_dst dirty
printf 'changed\n' >"$root/dirty/base"
got=0
out=$(printf 'y\n' | git copy $ask_all "$quoted_names" "$root/dirty" 2>&1) ||
    got=$?
[ "$got" -eq 2 ] || fail "dirty exited $got, want 2"
case $out in
    *'uncommitted changes'*) ;;
    *) fail "dirty did not name the uncommitted changes: $out" ;;
esac
case $out in
    *'Copy it?'*) fail 'dirty asked about a path before checking the destination' ;;
esac
[ ! -e "$(git -C "$root/dirty" rev-parse --absolute-git-dir)/git-copy/state.sqlite" ] ||
    fail 'dirty left progress behind'

# An am session already in progress is named, rather than the worktree being
# reported as merely uncommitted.
new_dst mid-am
printf 'src\n' >"$src/base"
git -C "$src" add base
git -C "$src" commit -qm 'add base'
printf 'src v2\n' >"$src/base"
git -C "$src" commit -qam 'update base'
git -C "$src" format-patch --stdout -1 HEAD >"$root/base.patch"
git -C "$root/mid-am" am "$root/base.patch" >/dev/null 2>&1 || true
gitdir=$(git -C "$root/mid-am" rev-parse --absolute-git-dir)
[ -d "$gitdir/rebase-apply" ] || fail 'mid-am did not start an am session'
got=0
out=$(git copy -1 "$root/mid-am" 2>&1) || got=$?
[ "$got" -eq 2 ] || fail "mid-am exited $got, want 2"
case $out in
    *'am session in progress'*) ;;
    *) fail "mid-am did not name the am session: $out" ;;
esac
git -C "$root/mid-am" am --abort >/dev/null 2>&1 || true

echo PASS
