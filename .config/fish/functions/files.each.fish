function files.each --description 'Run a command once per file, with tail-style headers'
    # usage:
    #   files.each CMD [ARGS...] -- FILE...
    #   ... | files.each CMD [ARGS...]
    #
    # CMD gets the file appended, or every {} in ARGS replaced by it.
    # Headers are printed only for multiple files, like tail(1).

    set -l sep (contains -i -- -- $argv)
    set -l cmd
    set -l files

    if test -n "$sep"
        set cmd $argv[1..(math $sep - 1)]
        set files $argv[(math $sep + 1)..-1]
    else if not test -t 0
        # No explicit file list: read one path per line from stdin.
        set cmd $argv
        set files (cat)
    else
        set cmd $argv
    end

    if test (count $cmd) -eq 0
        echo 'usage: files.each CMD [ARGS...] -- FILE...' >&2
        echo '       ... | files.each CMD [ARGS...]' >&2
        return 2
    end

    if test (count $files) -eq 0
        return 0
    end

    set -l headers 0
    if test (count $files) -gt 1
        set headers 1
    end

    set -l ret 0
    set -l first 1

    for file in $files
        if test $headers -eq 1
            test $first -eq 0; and printf '\n'
            if test "$file" = -
                printf '==> standard input <==\n'
            else
                printf '==> %s <==\n' "$file"
            end
        end
        set first 0

        set -l run $cmd
        if string match -q -- '*{}*' $run
            set run (string replace -- '{}' "$file" $run)
        else
            set -a run $file
        end

        # Fish keywords cannot be expanded as a command name, so spell
        # out the ones that make sense here.
        switch $run[1]
            case command
                command $run[2..-1]
            case builtin
                builtin $run[2..-1]
            case '*'
                $run
        end
        or set ret $status
    end

    return $ret
end
