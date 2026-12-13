#!/bin/sh -eu
# 0BSD (BSD Zero Clause)
# shellcheck enable=

cd "$(dirname "$0")"
PATH=$PWD:$PATH
export PATH

repo=$(mktemp -d)
trap 'rm -rf "$repo"' EXIT

git -C "$repo" init -q
git -C "$repo" config user.email test@example.com
git -C "$repo" config user.name Test

# Initial commit: enough content in rename-me.txt for rename detection.
echo keep > "$repo/keep.txt"
echo mod > "$repo/mod.txt"
echo gone > "$repo/gone.txt"
echo gone2 > "$repo/gone2.txt"
echo gone3 > "$repo/gone3.txt"
echo staged > "$repo/staged-mod.txt"
for n in 1 2 3 4 5 6 7 8 9 10; do
    echo "rename line $n" >> "$repo/rename-me.txt"
done
git -C "$repo" add .
git -C "$repo" commit -qm initial

# Second commit: one of each status.
git -C "$repo" mv rename-me.txt renamed.txt
echo mod2 >> "$repo/mod.txt"
rm "$repo/gone.txt"
echo added > "$repo/added.txt"
git -C "$repo" add -A
git -C "$repo" commit -qm second

fail () {
    echo "FAIL: $*" >&2
    exit 1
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

check_sorted () {
    want=$(printf '%s\n' "$1" | sort)
    shift
    got=$("$@" | sort) || fail "'$*' failed"
    if [ "$got" != "$want" ]; then
        printf 'FAIL: %s\ngot:\n%s\nwant:\n%s\n' "$*" "$got" "$want" >&2
        exit 1
    fi
}

cd "$repo"

# A single revision means that commit's own changes, not "since then".
check 'added.txt
mod.txt' git files HEAD
check 'added.txt' git added HEAD
check 'mod.txt' git modified HEAD
check 'gone.txt' git deleted HEAD
check 'rename-me.txt' git renamed HEAD
check 'renamed.txt' git renamed --field=new HEAD
check 'rename-me.txt -> renamed.txt' git renamed --field=both HEAD
check 'added.txt
mod.txt' git files HEAD~1..HEAD
check 'mod.txt' git files HEAD -- mod.txt

# The root commit shows all of its added files.
check_sorted 'keep.txt
mod.txt
gone.txt
gone2.txt
gone3.txt
staged-mod.txt
rename-me.txt' git files HEAD~1

# Working tree: one entry for each class.
git mv renamed.txt moved-again.txt
git rm -q gone3.txt
echo mod3 >> mod.txt
rm keep.txt gone2.txt
echo untracked > untracked.txt
echo staged > staged.txt
git add staged.txt
echo staged-mod2 >> staged-mod.txt
git add staged-mod.txt

check 'staged.txt' git added
check_sorted 'gone2.txt
keep.txt' git deleted
check 'gone3.txt' git deleted --staged
check 'mod.txt' git modified
check 'mod.txt' git modified -- mod.txt
check 'staged-mod.txt' git modified --staged
check 'renamed.txt' git renamed
check 'moved-again.txt' git renamed --field=new
check 'renamed.txt -> moved-again.txt' git renamed --field=both
check 'untracked.txt' git untracked
check_sorted 'mod.txt
staged-mod.txt
staged.txt' git files

# Ignored paths come from git status --ignored; whole ignored directories are
# reported as one entry.
printf 'ignored.txt\nignored-dir/\n' > .gitignore
echo ignored > ignored.txt
mkdir ignored-dir
echo inside > ignored-dir/inside.txt
check_sorted 'ignored-dir/
ignored.txt' git ignored
check 'ignored.txt' git ignored -- ignored.txt
status=0
git-files --class='!!' HEAD >/dev/null 2>&1 || status=$?
if [ "$status" -ne 2 ]; then
    fail "git files --class=!! HEAD exited $status, want 2"
fi

# A range walks history, so renames that were later deleted are still found.
git add -A
git commit -qm 'working tree changes'
git mv moved-again.txt renamed-then-deleted.txt
git commit -qm 'rename again'
git rm -q renamed-then-deleted.txt
git commit -qm 'delete renamed file'
check 'moved-again.txt' git renamed HEAD~2..HEAD
check 'renamed-then-deleted.txt' git renamed --field=new HEAD~2..HEAD
check 'moved-again.txt -> renamed-then-deleted.txt' git renamed --field=both HEAD~2..HEAD
check 'renamed.txt
moved-again.txt' git renamed HEAD~3..HEAD

# The other status wrappers also walk ranges.
echo added > added-then-deleted.txt
git add added-then-deleted.txt
git commit -qm 'add file'
git rm -q added-then-deleted.txt
git commit -qm 'delete added file'
check 'added-then-deleted.txt' git added HEAD~2..HEAD
check 'added-then-deleted.txt' git deleted HEAD~2..HEAD

echo modified > modified-then-deleted.txt
git add modified-then-deleted.txt
git commit -qm 'add modified file'
echo changed > modified-then-deleted.txt
git commit -qam 'modify file'
git rm -q modified-then-deleted.txt
git commit -qm 'delete modified file'
check 'modified-then-deleted.txt' git modified HEAD~3..HEAD

echo typechanged > type-then-deleted.txt
git add type-then-deleted.txt
git commit -qm 'add type file'
ln -sf target type-then-deleted.txt
git add -A
git commit -qm 'change file type'
git rm -q type-then-deleted.txt
git commit -qm 'delete type file'
check 'type-then-deleted.txt' git typechanged HEAD~3..HEAD

# Bad options are rejected.
status=0
git files --field=bogus >/dev/null 2>&1 || status=$?
if [ "$status" -ne 2 ]; then
    fail "git files --field=bogus exited $status, want 2"
fi

echo PASS
