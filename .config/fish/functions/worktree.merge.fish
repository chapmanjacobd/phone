function worktree.merge --description 'Merge a worktree branch, then remove the worktree and branch'
    set -l target (command git-worktree-merge $argv)
    set -l rc $status
    test $rc -eq 0; or return $rc

    if test -n "$target"
        cd $target
    end
end
