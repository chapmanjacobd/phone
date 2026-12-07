function worktree.create --description 'Create a branch in a new linked worktree and cd into it'
    set -l target (command git-worktree-create $argv)
    set -l rc $status
    test $rc -eq 0; or return $rc

    if test -n "$target"
        cd $target
    end
end
