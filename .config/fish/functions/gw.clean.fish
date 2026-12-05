# Return to the main checkout, remove every linked worktree that git will
# remove without --force, then switch to the default branch. Worktrees with
# uncommitted or untracked files are left in place and reported.
function gw.clean --description 'Remove all clean linked worktrees, return to the main repo root, and switch to the default branch'
    if not functions -q _worktree_repo_root
        source $__fish_config_dir/functions/_worktree_helpers.fish
    end

    set -l repo (_worktree_repo_root (pwd))
    if test -z "$repo"
        echo 'gw.clean: not inside a git repository' >&2
        return 1
    end

    cd $repo
    or return

    for line in (git worktree list --porcelain)
        string match -q 'worktree *' -- $line
        or continue

        set -l path (string replace -r '^worktree ' '' -- $line)
        test "$path" = "$repo"
        and continue

        if git worktree remove -- $path
            printf 'gw.clean: removed %s\n' $path
        else
            printf 'gw.clean: left %s in place (dirty or otherwise not removable)\n' $path >&2
        end
    end

    set -l branch (git main)
    if test -z "$branch"
        echo 'gw.clean: could not determine the default branch' >&2
        return 1
    end

    git switch $branch
end
