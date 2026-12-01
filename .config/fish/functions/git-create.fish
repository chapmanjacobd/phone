function git-create --description 'Create a branch, in a linked worktree when the repository already uses them'
    set -l target (command git-create $argv)
    set -l rc $status
    test $rc -eq 0; or return $rc

    if test -n "$target"
        cd $target
    end
end
