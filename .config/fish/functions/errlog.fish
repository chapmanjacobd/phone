function __errlog_path
    set --local state_dir $HOME/.local/state/tasker
    if set -q XDG_STATE_HOME
        set state_dir $XDG_STATE_HOME/tasker
    end
    echo $state_dir/errors.jsonl
end

function errlog --description 'Append and search structured error messages'
    set --local file (__errlog_path)
    set --local state_dir (path dirname $file)
    set --local command $argv[1]
    set --erase argv[1]

    switch $command
        case add
            set --local from_stdin false
            if test "$argv[1]" = --stdin
                set from_stdin true
                set --erase argv[1]
            end

            set --local source $argv[1]
            set --erase argv[1]
            test -n "$source"
            or set source manual

            set --local message
            if test $from_stdin = true
                set --local line
                while read --line line
                    set --append message $line
                end
                set message (string join ' ' -- $message)
            else
                set message (string join ' ' -- $argv)
            end
            test -n "$message"
            or set message '(empty)'
            set message (string sub --length 4096 -- $message)

            mkdir -p $state_dir
            chmod 700 $state_dir

            begin
                flock -x -w 5 9
                or begin
                    echo "errlog: could not lock $file" >&2
                    return 1
                end

                set --local timestamp (date --utc +%Y-%m-%dT%H:%M:%SZ)
                jq --null-input --compact-output \
                    --arg ts $timestamp \
                    --arg source $source \
                    --arg message $message \
                    '{ts: $ts, source: $source, message: $message}' >>$file
                or return 1
                chmod 600 $file
            end 9>$file.lock
        case tail
            test -f $file
            or begin
                echo "errlog: no entries" >&2
                return 1
            end

            set --local count 20
            if set -q argv[1]
                set count $argv[1]
            end
            if not string match --quiet --regex '^[0-9]+$' -- $count
                echo "errlog: count must be an integer" >&2
                return 2
            end
            tail --lines $count $file \
                | jq --raw-output '"\(.ts) [\(.source)] \(.message)"'
        case search
            test -n "$argv[1]"
            or begin
                echo "usage: errlog search <pattern>" >&2
                return 2
            end
            test -f $file
            or begin
                echo "errlog: no entries" >&2
                return 1
            end

            set --local lines (rg --ignore-case --no-heading --color never -- "$argv[1]" $file)
            set --local rg_status $status
            if test $rg_status -eq 2
                echo "errlog: invalid search pattern" >&2
                return 2
            end
            if test $rg_status -eq 1
                return 0
            end
            printf '%s\n' $lines \
                | jq --raw-output '"\(.ts) [\(.source)] \(.message)"'
        case stats
            test -f $file
            or begin
                echo "errlog: no entries" >&2
                return 1
            end

            jq --raw-output '.source' $file | sort | uniq --count | sort --numeric-sort --reverse
        case clear
            if test -f $file
                : >$file
                chmod 600 $file
            end
        case path
            echo $file
        case '*'
            echo "usage: errlog add [--stdin] <source> [message]" >&2
            echo "       errlog tail [count] | search <pattern> | stats | clear | path" >&2
            return 2
    end
end
