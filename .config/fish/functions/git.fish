# Defined via `source`

# Translate `git checkout -b <branch> [<start>]` and
# `git switch -c <branch> [<start>]` into git-create arguments. Print nothing
# for invocations git-create does not understand, so they stay with git.
function _git_create_args
    set -l create_flag $argv[1]
    set -l long_flag $argv[2]
    set -l args $argv[3..-1]

    set -l branch
    set -l start
    set -l track
    set -l i 1
    set -l n (count $args)

    while test $i -le $n
        set -l arg $args[$i]
        switch $arg
            case $create_flag $long_flag
                set i (math $i + 1)
                test $i -le $n; or return 0
                test -z "$branch"; or return 0
                set branch $args[$i]
            case "$long_flag=*"
                test -z "$branch"; or return 0
                set branch (string replace -- "$long_flag=" '' $arg)
            case -t --track --no-track
                set track $arg
            case '-*'
                return 0
            case '*'
                test -n "$branch"; or return 0
                test -z "$start"; or return 0
                set start $arg
        end
        set i (math $i + 1)
    end

    test -n "$branch"; or return 0
    printf '%s\n' $branch
    test -n "$track"; and printf '%s\n' $track
    test -n "$start"; and printf '%s\n' $start
    return 0
end

function git
    set -l cmd_args $argv

    if test (count $cmd_args) -ge 1
        switch $cmd_args[1]
            case create
                git-create $cmd_args[2..-1]
                return $status
            case checkout
                set -l create_args (_git_create_args -b --branch $cmd_args[2..-1])
                if test (count $create_args) -gt 0
                    git-create $create_args
                    return $status
                end
            case switch
                set -l create_args (_git_create_args -c --create $cmd_args[2..-1])
                if test (count $create_args) -gt 0
                    git-create $create_args
                    return $status
                end
        end
    end

    if test "$cmd_args[1]" = push

        set -l has_force false
        set -l remaining_args
        for arg in $cmd_args[2..-1]
            if test "$arg" = -f; or test "$arg" = --force
                set has_force true
            else
                set remaining_args $remaining_args $arg
            end
        end

        if $has_force
            command git-pushf $remaining_args
        else
            command git $argv
        end
        return $status
    end

    command git $argv
end
