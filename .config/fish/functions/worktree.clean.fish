function worktree.clean --description 'Remove clean linked worktrees and return to the main checkout on the default branch'
    set -l target (command git-worktree-clean $argv)
    set -l rc $status
    test $rc -eq 0; or return $rc

    if test -n "$target"
        cd $target
    end
end
