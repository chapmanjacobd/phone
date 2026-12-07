function worktree.delete --description 'Delete worktrees and cd out of a deleted checkout'
    set -l target (command git-worktree-delete $argv)
    set -l rc $status
    test $rc -eq 0; or return $rc

    if test -n "$target"
        cd $target
    end
end
