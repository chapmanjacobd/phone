#!/bin/sh -eu
# SPDX-License-Identifier: WTFPL
# shellcheck enable=

cd "$(dirname "$0")"
PATH=$PWD:$PATH
export PATH
samelog=$PWD/git-samelog

repo=$(mktemp -d)
trap 'rm -rf "$repo"' EXIT

git -C "$repo" init -q
git -C "$repo" config user.email test@example.com
git -C "$repo" config user.name Test

# one -> two -> empty (same tree as two). The reflog then moves back to two,
# branches from one, and returns, so it mixes same content, different
# content, and histories that are ahead, behind, or both.
echo one > "$repo/f"
git -C "$repo" add f
git -C "$repo" commit -qm one
a=$(git -C "$repo" rev-parse HEAD)

echo two > "$repo/f"
git -C "$repo" commit -qam two
b=$(git -C "$repo" rev-parse HEAD)

git -C "$repo" commit -q --allow-empty -m empty
git -C "$repo" reset -q --hard "$b"

main=$(git -C "$repo" symbolic-ref --short HEAD)
git -C "$repo" checkout -q -b other "$a"
echo three > "$repo/f"
git -C "$repo" commit -qam three
git -C "$repo" checkout -q "$main"

cd "$repo"

check_status () {
    want=$1
    shift
    got=0
    "$@" >/dev/null 2>&1 || got=$?
    if [ "$got" -ne "$want" ]; then
        echo "FAIL: '$*' exited $got, want $want" >&2
        exit 1
    fi
}

fail () {
    echo "FAIL: $*" >&2
    exit 1
}

# CONTENT and AHEAD/BEHIND against HEAD, which is "two".
rows=$(git samelog --no-header | awk '{print $1, $2}')
expected='same 0
+1/-1 +1/-1
+1/-1 -1
same 0
same +1
same 0
+1/-1 -1'
if [ "$rows" != "$expected" ]; then
    printf 'FAIL: unexpected rows\ngot:\n%s\nwant:\n%s\n' "$rows" "$expected" >&2
    exit 1
fi

# The header names both extra columns.
header=$(git samelog | sed -n '1p')
case $header in
    CONTENT*AHEAD/BEHIND*REFLOG) ;;
    *) fail "unexpected header '$header'" ;;
esac

# A different target changes both columns.
first=$(git samelog "$a" --no-header | sed -n '1p' | awk '{print $1, $2}')
if [ "$first" != '+1/-1 +1' ]; then
    fail "target $a gave '$first', want '+1/-1 +1'"
fi

# -r shows another reflog; its entries are then compared with HEAD.
rows=$(git samelog -r other --no-header | awk '{print $1, $2}')
expected='+1/-1 +1/-1
+1/-1 -1'
if [ "$rows" != "$expected" ]; then
    printf 'FAIL: unexpected other-reflog rows\ngot:\n%s\nwant:\n%s\n' "$rows" "$expected" >&2
    exit 1
fi

# Serial and parallel diff calculation produce the same rows.
if [ "$(git samelog --no-header)" != "$(git samelog -j1 --no-header)" ]; then
    fail 'serial and parallel output differ'
fi

# Same-content rows are green when color is on and plain when off.
esc=$(printf '\033')
out=$(git samelog --color=always --no-header | sed -n '1p')
printf '%s\n' "$out" | grep -qF "${esc}[32msame" ||
    fail "same was not green: '$out'"
if git samelog --color=never --no-header | grep -qF "${esc}[32m"; then
    fail "--color=never emitted color"
fi

# The default limit is the newest 100 entries, and -n/--all change it.
i=0
while [ "$i" -lt 105 ]; do
    i=$((i + 1))
    git commit -q --allow-empty -m "filler $i"
done
total=$(git reflog show --format='%H' | wc -l)
[ "$total" -gt 100 ] || fail "expected more than 100 reflog entries, got $total"

count=$(git samelog --no-header | wc -l)
[ "$count" -eq 100 ] || fail "default limit showed $count rows, want 100"

count=$(git samelog --max-count=5 --no-header | wc -l)
[ "$count" -eq 5 ] || fail "--max-count=5 showed $count rows, want 5"

count=$(git samelog --all --no-header | wc -l)
[ "$count" -eq "$total" ] || fail "--all showed $count rows, want $total"

rows=$(git samelog -n3 --no-header | awk '{print $1, $2}')
expected='same 0
same -1
same -2'
if [ "$rows" != "$expected" ]; then
    printf 'FAIL: unexpected newest rows\ngot:\n%s\nwant:\n%s\n' "$rows" "$expected" >&2
    exit 1
fi

check_status 0 "$samelog" --help
check_status 2 git samelog missing-ref
check_status 2 git samelog "$a" "$b"
check_status 2 git samelog -r
check_status 2 git samelog --color=sometimes
check_status 2 git samelog -n 0
check_status 2 git samelog -n
check_status 2 git samelog -j 0

echo PASS
