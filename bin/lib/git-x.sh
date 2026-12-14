#!/usr/bin/env bash
# shellcheck shell=bash
# Shared helpers for the git-x* cross-repository commands.
#
# A target names a repository, an optional ref, and an optional directory
# inside that ref:
#
#     REPO[@REF][:PATH]
#
#   ../other             another checkout at HEAD
#   ../other@main        one of its branches
#   ../other@main:src    a directory; paths are reported relative to it
#   /srv/mirror.git@v1   a bare repository
#
# The repository must be an existing directory; "." and ".." are fine. When a
# path is given it must be a directory, so a target is always a tree. Neither
# repository is fetched, checked out, or written to.
#
# Paths inside a target are relative to REF, never to the current directory:
# "REPO@REF:src" reports "foo.c" for "src/foo.c", which is what makes a
# vendored directory comparable with another repository's root.

GX_NAME=${GX_NAME:-git-x}

gx_die() {
    printf '%s: %s\n' "$GX_NAME" "$*" >&2
    exit 2
}

# gx_parse_target <target> [<allow-file>]
# Sets GX_TARGET, GX_REPO, GX_REF, GX_PATH, GX_TYPE, and GX_TREEISH.
gx_parse_target() {
    local target=$1 allow_file=${2:-0} rest path=

    [ -n "$target" ] || gx_die 'empty target'

    case $target in
        *:*) path=${target#*:}; rest=${target%%:*} ;;
        *)   rest=$target ;;
    esac

    case $rest in
        '~')   rest=$HOME ;;
        '~/'*) rest=$HOME/${rest#\~/} ;;
    esac

    if [ -d "$rest" ]; then
        GX_REPO=$rest
        GX_REF=HEAD
    elif [[ $rest == *@* ]]; then
        GX_REPO=${rest%@*}
        GX_REF=${rest##*@}
    else
        GX_REPO=$rest
        GX_REF=HEAD
    fi

    [ -n "$GX_REPO" ] || GX_REPO=.
    [ -n "$GX_REF" ] || GX_REF=HEAD

    path=${path#./}
    while [ "${path%/}" != "$path" ]; do path=${path%/}; done

    git -C "$GX_REPO" rev-parse --git-dir >/dev/null 2>&1 ||
        gx_die "not a git repository: $GX_REPO"

    git -C "$GX_REPO" rev-parse --verify --quiet --end-of-options "$GX_REF^{tree}" >/dev/null 2>&1 ||
        gx_die "no such ref in $GX_REPO: $GX_REF"

    GX_TARGET=$target
    GX_PATH=$path
    GX_TYPE=tree
    if [ -n "$path" ]; then
        GX_TYPE=$(git -C "$GX_REPO" cat-file -t "$GX_REF:$path" 2>/dev/null) ||
            gx_die "no such path in $target: $path"
        if [ "$GX_TYPE" != tree ] && [ "$allow_file" != 1 ]; then
            gx_die "not a directory in $target: $path"
        fi
    fi

    GX_TREEISH=$GX_REF
    [ -z "$path" ] || GX_TREEISH="$GX_REF:$path"
}

# Print "mode type oid<TAB>path" records, NUL separated, for the tree named by
# the last gx_parse_target. Recursive, and paths are relative to that tree.
gx_ls_tree() {
    git -C "$GX_REPO" ls-tree -r -z --full-tree "$GX_TREEISH"
}

# gx_split_entry <record>
# Sets GX_ENTRY_MODE, GX_ENTRY_TYPE, GX_ENTRY_OID, GX_ENTRY_PATH.
gx_split_entry() {
    local rec=$1 rest
    GX_ENTRY_MODE=${rec%% *}
    rest=${rec#* }
    GX_ENTRY_TYPE=${rest%% *}
    rest=${rest#* }
    GX_ENTRY_OID=${rest%%$'\t'*}
    GX_ENTRY_PATH=${rest#*$'\t'}
}

# gx_object_format <repo>
gx_object_format() {
    local fmt
    fmt=$(git -C "$1" rev-parse --show-object-format 2>/dev/null) || fmt=sha1
    printf '%s' "${fmt:-sha1}"
}

# gx_load <target> <map-name>
# Fills the named associative array with "mode oid" keyed by path, and leaves
# the resolved target in GX_LAST_*.
gx_load() {
    local target=$1 rec
    local -n _map=$2

    gx_parse_target "$target"
    GX_LAST_REPO=$GX_REPO
    GX_LAST_REF=$GX_REF
    GX_LAST_PATH=$GX_PATH
    GX_LAST_LABEL=$GX_TARGET

    _map=()
    while IFS= read -r -d '' rec; do
        gx_split_entry "$rec"
        _map[$GX_ENTRY_PATH]="$GX_ENTRY_MODE $GX_ENTRY_OID"
    done < <(gx_ls_tree)
}

# gx_sort_paths <array-name>
gx_sort_paths() {
    local -n _arr=$1
    ((${#_arr[@]})) || return 0
    mapfile -d '' -t _arr < <(printf '%s\0' "${_arr[@]}" | LC_ALL=C sort -z)
}

# gx_compare <a> <b> [<detect-moves>]
# Fills the GX_* result globals:
#   GX_ONLY_A, GX_ONLY_B, GX_MOD, GX_MODE, GX_SAME_PATHS  sorted path arrays
#   GX_MOVE_FROM, GX_MOVE_TO                             parallel, sorted by from
#   GX_SAME                                              count of identical paths
#   GX_LABEL_A, GX_LABEL_B, GX_REPO_A, GX_REPO_B, GX_PATH_A, GX_PATH_B
gx_compare() {
    local a=$1 b=$2 want_moves=${3:-0}
    local p pa pb amode aoid bmode boid fmt_a fmt_b
    local -a left_a left_b
    local -A paired_a=() paired_b=() a_by_oid=() to_by_from=()

    declare -gA GX_A=() GX_B=()
    declare -ga GX_ONLY_A=() GX_ONLY_B=() GX_MOD=() GX_MODE=() GX_SAME_PATHS=()
    declare -ga GX_MOVE_FROM=() GX_MOVE_TO=()
    GX_SAME=0

    gx_load "$a" GX_A
    GX_REPO_A=$GX_LAST_REPO
    GX_PATH_A=$GX_LAST_PATH
    GX_LABEL_A=$GX_LAST_LABEL
    fmt_a=$(gx_object_format "$GX_REPO_A")

    gx_load "$b" GX_B
    GX_REPO_B=$GX_LAST_REPO
    GX_PATH_B=$GX_LAST_PATH
    GX_LABEL_B=$GX_LAST_LABEL
    fmt_b=$(gx_object_format "$GX_REPO_B")

    [ "$fmt_a" = "$fmt_b" ] ||
        gx_die "object formats differ: $GX_LABEL_A is $fmt_a, $GX_LABEL_B is $fmt_b"

    for p in "${!GX_A[@]}"; do
        if [ -n "${GX_B[$p]+x}" ]; then
            amode=${GX_A[$p]%% *}
            aoid=${GX_A[$p]#* }
            bmode=${GX_B[$p]%% *}
            boid=${GX_B[$p]#* }
            if [ "$aoid" != "$boid" ]; then
                GX_MOD+=("$p")
            elif [ "$amode" != "$bmode" ]; then
                GX_MODE+=("$p")
            else
                GX_SAME_PATHS+=("$p")
            fi
        else
            GX_ONLY_A+=("$p")
        fi
    done
    for p in "${!GX_B[@]}"; do
        [ -n "${GX_A[$p]+x}" ] || GX_ONLY_B+=("$p")
    done

    gx_sort_paths GX_ONLY_A
    gx_sort_paths GX_ONLY_B
    gx_sort_paths GX_MOD
    gx_sort_paths GX_MODE
    gx_sort_paths GX_SAME_PATHS
    GX_SAME=${#GX_SAME_PATHS[@]}

    if [ "$want_moves" = 1 ] && ((${#GX_ONLY_A[@]} && ${#GX_ONLY_B[@]})); then
        # Identical content under a different path is a move, not a
        # delete plus an add. Only the first path with a given object id can
        # claim a partner, so duplicates stay as add/delete.
        for p in "${GX_ONLY_A[@]}"; do
            aoid=${GX_A[$p]#* }
            [ -n "${a_by_oid[$aoid]+x}" ] || a_by_oid[$aoid]=$p
        done
        for pb in "${GX_ONLY_B[@]}"; do
            boid=${GX_B[$pb]#* }
            pa=${a_by_oid[$boid]:-}
            if [ -n "$pa" ] && [ -z "${paired_a[$pa]+x}" ]; then
                paired_a[$pa]=1
                paired_b[$pb]=1
                to_by_from[$pa]=$pb
            fi
        done
        left_a=()
        for p in "${GX_ONLY_A[@]}"; do
            [ -n "${paired_a[$p]+x}" ] || left_a+=("$p")
        done
        left_b=()
        for p in "${GX_ONLY_B[@]}"; do
            [ -n "${paired_b[$p]+x}" ] || left_b+=("$p")
        done
        GX_ONLY_A=("${left_a[@]}")
        GX_ONLY_B=("${left_b[@]}")
        if ((${#to_by_from[@]})); then
            mapfile -d '' -t GX_MOVE_FROM < <(printf '%s\0' "${!to_by_from[@]}" | LC_ALL=C sort -z)
            for pa in "${GX_MOVE_FROM[@]}"; do
                GX_MOVE_TO+=("${to_by_from[$pa]}")
            done
        fi
    fi
}

# gx_write_blob <repo> <mode> <oid> <destination>
# Materializes one tree entry, preserving the executable bit and symlinks.
gx_write_blob() {
    local repo=$1 mode=$2 oid=$3 dest=$4
    mkdir -p -- "$(dirname -- "$dest")"
    case $mode in
        120000) ln -s -- "$(git -C "$repo" cat-file blob "$oid")" "$dest" ;;
        160000) : ;; # submodule; the caller reports these itself
        *)
            git -C "$repo" cat-file blob "$oid" > "$dest"
            [ "$mode" != 100755 ] || chmod 755 "$dest"
            ;;
    esac
}

# gx_glob_match <path> [<glob>...]
# Globs match the whole target-relative path; * also matches "/".
gx_glob_match() {
    local path=$1 g
    shift
    (($#)) || return 0
    for g in "$@"; do
        # shellcheck disable=SC2254
        case $path in $g) return 0 ;; esac
    done
    return 1
}
