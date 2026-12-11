function cmdsub.expand --description 'Replace the command substitution under the cursor with its output'
    # cmdsub.expand
    #
    # Expands the innermost command substitution that contains the cursor and
    # pastes its output into the command line. Returns 1 when there is no
    # substitution to expand.
    set -l buffer (commandline)
    set -l cursor (commandline --cursor)

    set -l found (cmdsub.locate -- "$buffer" $cursor | string split ' ')
    if test (count $found) -ne 4
        return 1
    end

    set -l start $found[1]
    set -l end $found[2]
    set -l kind $found[3]
    set -l quoted $found[4]

    # Skip the opening ( or $(.
    set -l inner_start (math $start + 1)
    if test "$kind" = dollar
        set inner_start (math $inner_start + 1)
    end
    set -l inner ''
    if test $inner_start -le (math $end - 1)
        set inner (string sub --start=$inner_start --end=(math $end - 1) -- $buffer)
    end

    # fish itself evaluates command substitutions in-process, so eval sees the
    # same variables and functions and leaves the same side effects that
    # running the line later would.
    set -l output (eval $inner)

    # Inside double quotes the output stays one argument, so keep its newlines
    # and escape what the surrounding quotes would otherwise expand.
    # Unquoted substitutions split on newlines but not on spaces, so quote each
    # line as its own token instead of pasting raw text.
    set -l replacement ''
    if test (count $output) -gt 0
        if test "$quoted" = yes
            set replacement (string join \n -- $output)
            set replacement (string replace -a -- "\\" "\\\\" "$replacement")
            set replacement (string replace -a -- "\$" "\\\$" "$replacement")
            set replacement (string replace -a -- "\"" "\\\"" "$replacement")
        else
            set replacement (string join ' ' -- (string escape -- $output))
        end
    end

    set -l before ''
    if test $start -gt 1
        set before (string sub --end=(math $start - 1) -- $buffer)
    end
    set -l after ''
    set -l char_count (string length -- $buffer)
    if test $end -lt $char_count
        set after (string sub --start=(math $end + 1) -- $buffer)
    end

    commandline --replace -- "$before$replacement$after"
    commandline --cursor (math $start - 1 + (string length -- "$replacement"))
end
