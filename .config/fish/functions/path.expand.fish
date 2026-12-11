function path.expand --description 'Replace a dot token at the cursor with the directory it names'
    # path.expand
    #
    # Turns `.` into the current directory, `..` into its parent, and each
    # extra dot one level further up, written with ~/ when under $HOME and
    # with a trailing slash so a child path can be typed straight after it.
    # Returns 1 when there is no dot token to expand.
    set -l buffer (commandline)
    set -l cursor (commandline --cursor)

    set -l base $PWD
    if test -z "$base"
        set base (command pwd)
    end

    set -l found (path.expand.token -- "$buffer" $cursor "$base" "$HOME")
    if test (count $found) -ne 2
        return 1
    end

    set -l start $found[1]
    set -l display $found[2]

    set -l before ''
    if test $start -gt 0
        set before (string sub --end=$start -- $buffer)
    end
    set -l after ''
    if test $cursor -lt (string length -- $buffer)
        set after (string sub --start=(math $cursor + 1) -- $buffer)
    end

    commandline --replace -- "$before$display$after"
    commandline --cursor (math $start + (string length -- "$display"))
end
