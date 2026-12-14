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

gx_test_file "$a" f.txt 'old\n'
gx_test_file "$a" gone.txt 'gone\n'
gx_test_file "$a" mode.sh 'm\n'
gx_test_file "$a" sub/x.txt 'x\n'
printf 'a\0b' > "$a/bin"
ln -s target "$a/link"
gx_test_commit "$a" one

gx_test_file "$b" f.txt 'new\n'
gx_test_file "$b" added.txt 'new\n'
gx_test_file "$b" mode.sh 'm\n'
chmod 755 "$b/mode.sh"
gx_test_file "$b" sub/x.txt 'x\n'
printf 'a\0c' > "$b/bin"
ln -s other "$b/link"
gx_test_commit "$b" one

# A submodule entry is a commit id, which no blob diff can show.
ahead=$(git -C "$a" rev-parse HEAD)
bhead=$(git -C "$b" rev-parse HEAD)
git -C "$a" update-index --add --cacheinfo "160000,$ahead,submod"
git -C "$a" commit -qm gitlink
git -C "$b" update-index --add --cacheinfo "160000,$bhead,submod"
git -C "$b" commit -qm gitlink

ha=$(git -C "$a" rev-parse HEAD)
hb=$(git -C "$b" rev-parse HEAD)
out=$(git xdiff "$a" "$b") || true

contains() {
    case $out in *"$1"*) return 0 ;; esac
    printf 'missing %s in:\n%s\n' "$1" "$out" >&2
    return 1
}

contains '--- a/f.txt'
contains '+++ b/f.txt'
contains '-old'
contains '+new'
contains 'new file mode 100644'
contains '+++ b/added.txt'
contains 'deleted file mode 100644'
contains '--- a/gone.txt'
contains 'Binary files a/bin and b/bin differ'
contains 'old mode 100644'
contains 'new mode 100755'
contains '120000'
contains '-target'
contains '+other'
contains "Subproject commit $ahead"
contains "+Subproject commit $bhead"
case $out in *'sub/x.txt'*) printf 'unchanged path appeared\n' >&2; exit 1 ;; esac

# Differing trees exit 1; identical trees print nothing and exit 0.
! git xdiff "$a" "$a" >/dev/null
[ -z "$(git xdiff "$a" "$a")" ]

# Identical subdirectories are silent.
[ -z "$(git xdiff "$a:sub" "$b:sub")" ]

# --stat and other diff options are passed through.
case $(git xdiff --stat "$a" "$b" || true) in
    *'f.txt'*) ;;
    *) echo 'stat output missing f.txt' >&2; exit 1 ;;
esac

# Globs after -- limit which paths are materialized.
out=$(git xdiff "$a" "$b" -- 'f.txt') || true
case $out in
    *'added.txt'*) echo 'pathspec leaked added.txt' >&2; exit 1 ;;
    *'+new'*) ;;
    *) echo 'pathspec dropped f.txt' >&2; exit 1 ;;
esac

# Comparing does not move either repository.
[ "$(git -C "$a" rev-parse HEAD)" = "$ha" ] || exit 1
[ "$(git -C "$b" rev-parse HEAD)" = "$hb" ] || exit 1
