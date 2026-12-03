if not functions -q _worktree_ensure
    source $__fish_config_dir/functions/_worktree_helpers.fish
end

# Prefer a repository root or worktree over one of its subdirectories when the
# query also names the root or its branch. zoxide matches keywords against
# path components and ranks only by frecency, so `z captiveportal` otherwise
# lands in iiab/roles/captiveportal even when the captiveportal/samsung
# worktree is the intended target.
function _z_prefer_root --argument-names result
    set -l keywords $argv[2..-1]
    set -l repo (_worktree_repo_root "$result")
    test -n "$repo"; or return 1

    # The match is already a repository root or worktree root.
    test "$repo" != "$result"; or return 1

    set -l pwd (__zoxide_pwd)
    set -l matches
    for row in (_worktree_list "$repo")
        set -l parts (string split \t -- $row)
        set -l path $parts[2]
        test "$path" = "$pwd"; and continue
        if _worktree_root_matches "$path" "$parts[1]" $keywords
            set -a matches $path
        end
    end

    # Only override when a single root or worktree matches. With several,
    # zoxide's own frecency ranking is a better tie-breaker than the order of
    # `git worktree list`.
    test (count $matches) -eq 1; or return 1
    printf '%s\n' $matches[1]
end

# Find a repository root or worktree reached through a non-final path
# component. Appending a slash relaxes zoxide's last-component rule, so
# `z captiveportal` can still find
# ~/.git-worktrees/iiab/captiveportal/samsung when the exact query misses.
function _z_relaxed_root
    set -l keywords $argv
    set -l last $keywords[-1]
    if not string match -q -- '*/' $last
        set keywords[-1] "$last/"
    end

    for dir in (command zoxide query --list --exclude (__zoxide_pwd) -- $keywords 2>/dev/null | head -n 50)
        test -d "$dir"; or continue

        set -l toplevel (git -C "$dir" rev-parse --show-toplevel 2>/dev/null)
        test -n "$toplevel"; or continue
        test (path resolve -- "$dir") = (path resolve -- "$toplevel"); or continue

        set -l branch (git -C "$dir" symbolic-ref --quiet --short HEAD 2>/dev/null)
        if _worktree_root_matches "$dir" "$branch" $argv
            printf '%s\n' "$dir"
            return 0
        end
    end

    return 1
end

# zoxide jump with a git worktree fallback. `z project branch` still behaves
# like zoxide first, but when that lookup fails it resolves `project` and jumps
# to (or creates) the branch worktree instead of making you run several git
# commands. A repository root or worktree also wins over one of its
# subdirectories when the query names it.
function z --wraps=__zoxide_z --description 'zoxide jump, preferring repo roots and worktrees, creating missing worktrees on a failed repo+branch lookup'
    set -l argc (builtin count $argv)

    # Directories, `-`, and no arguments keep their plain zoxide (or cd)
    # behavior.
    if test $argc -eq 1; and test -d "$argv[1]"
        __zoxide_z $argv
        return
    end

    if test $argc -ge 1
        and test "$argv[1]" != --
        and not string match -q -- '-*' $argv[1]

        # Query silently so a failed lookup does not print "zoxide: no match
        # found" before the root/worktree fallbacks run.
        set -l result (command zoxide query --exclude (__zoxide_pwd) -- $argv 2>/dev/null)
        if test $status -eq 0; and test -n "$result"
            set -l preferred (_z_prefer_root $result $argv)
            if test -n "$preferred"
                __zoxide_cd $preferred
            else
                __zoxide_cd $result
            end
            return 0
        end

        set -l relaxed (_z_relaxed_root $argv)
        if test -n "$relaxed"
            __zoxide_cd $relaxed
            return 0
        end

        if test $argc -ge 2
            set -l branch $argv[-1]
            set -l repo (_worktree_pick_repo $argv[1..-2])
            if test -z "$repo"
                # No repository matched. Delegate to zoxide for its normal error.
                __zoxide_z $argv
                return
            end

            # Preserve directory jumping for an existing but unindexed
            # subdirectory instead of creating a branch that happens to share
            # its name.
            if test -d "$repo/$branch"
                __zoxide_cd "$repo/$branch"
                return 0
            end

            _worktree_ensure "$repo" "$branch"
            return
        end
    end

    __zoxide_z $argv
end
